"""Kiểm chéo ngoại tuyến, không nhập mã chấm điểm của nhóm. Python 3.12 + numpy + pyulog."""
from pathlib import Path
import numpy as np, json, sys, csv
from pyulog import ULog
root = Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()
ev = root / 'sim/evidence'
get = lambda f: json.loads(f.read_text())
ma = get(ev/'m4_manifest.json')['attempts']
mb = get(ev/'m5_manifest.json')['attempts']
keys=('mode','image_id','px4_binary_sha256','config_sha256','mission_sha256','patch_sha256','world_sha256','runner_sha256','runtime_params')
print('Earlier attempts with matching fields:', [(r['run_id'],r['status']) for r in ma if all(r.get(k)==mb[0][k] for k in keys)])
assert len(mb)==3 and all(all(r[k]==mb[0][k] for k in keys) for r in mb)

def extract(p):
    log=ULog(str(p)); read=lambda n:log.get_dataset(n).data
    g=read('vehicle_local_position_groundtruth');gt=g['timestamp_sample']/1e6;xyz=np.column_stack([g[k] for k in 'xyz']).astype(float)
    assert np.all(np.diff(gt)>0) and np.isfinite(xyz).all()
    def at(t):
        assert gt[0]<=np.min(t)<=np.max(t)<=gt[-1]
        return np.stack([np.interp(t,gt,k) for k in xyz.T],axis=-1)
    def track(lo,hi):
        q=gt[(gt>lo)&(gt<hi)]; times=np.r_[lo,q,hi]; assert 0<np.max(np.diff(times))<=.25 and np.all(np.diff(times)>0)
        return at(times)
    return read,at,track

def check_nominal(r):
    b=ev/'m4_flight_logs'/('proto_'+r['run_id']); s=get(b.with_suffix('.json')); read,at,track=extract(b.with_suffix('.ulg'))
    t=s['t_ground_sim'];x=s['t_hover_start_sim'];y=s['t_hover_end_sim'];start=s['t_square_start_sim'];end=s['t_square_end_sim']
    with b.with_suffix('.csv').open() as f:rows=list(csv.DictReader(f))
    real=float(next(z['t_sim_s'] for z in rows if z['phase']=='HOVER_HOLD' and not z['event']))
    assert abs(real-x)<1e-6 and y-real>=30 and s['config']['square_size_m']==2
    g0=at(t);h=track(x,y); alt=g0[2]-h[:,2]; e=read('vehicle_local_position');te=e['timestamp_sample']/1e6
    delta=np.array([np.interp(t,te,e[k]) for k in 'xy'])-s['hover_anchor_ned_m'][:2]
    err=np.linalg.norm(h[:,:2]-g0[:2]+delta,axis=1); assert err.max()<=.5 and alt.min()>=1 and alt.max()<=1.5
    xy=track(start,end)[:,:2]-g0[:2]+delta
    corners=at([z['dwell_end_sim'] for z in s['square_schedule']])[:,:2]-g0[:2]+delta; targets=np.array([[0,0],[2,0],[2,2],[0,2],[0,0]])
    lengths=np.linalg.norm(np.diff(corners,axis=0),axis=1); deviations=np.linalg.norm(corners[1:]-targets[1:],axis=1)
    edge=np.where(((xy>=0)&(xy<=2)).all(axis=1),np.minimum(xy,2-xy).min(axis=1),np.linalg.norm(np.clip(xy,0,2)-xy,axis=1))
    flags=read('estimator_status_flags'); ts=flags['timestamp']/1e6; a=np.searchsorted(ts,x,side='right')-1; j=np.searchsorted(ts,end,side='right');assert 0<=a<j<len(ts) and np.max(np.diff(ts[a:j+1]))<=1.25
    for key in ('cs_gnss_pos','cs_gnss_vel','cs_gnss_yaw','cs_gps_hgt','cs_ev_pos','cs_ev_vel','cs_ev_hgt','cs_ev_yaw','cs_opt_flow','cs_rng_hgt'):
        assert (flags[key][a:j]==int(key in ('cs_opt_flow','cs_rng_hgt'))).all()
    gps=read('sensor_gps')
    assert not np.any(gps['fix_type']) and not np.any(gps['satellites_used'])
    assert all(np.all(flags[k][a:j]==1) for k in ['cs_baro_hgt','cs_mag_hdg'])
    for name in ('estimator_aid_src_baro_hgt','estimator_aid_src_mag','estimator_aid_src_optical_flow','estimator_aid_src_rng_hgt'):
        aid=read(name);stamp=aid['timestamp']/1e6
        for low,high in ((x,y),(start,end)):
            assert np.any(aid['fused'][(stamp>=low)&(stamp<=high)]==1),name
    print('sensor_gps, no fix',len(gps['timestamp']))
    measures=[y-x,alt.min(),alt.max(),err.max(),np.sqrt((err**2).mean()),np.percentile(err,95),np.linalg.norm(h[:,:2]-h[0,:2],axis=1).max(),end-start,edge.max(),np.linalg.norm(xy[-1]-xy[0]),deviations.max(),lengths.min(),lengths.max()]
    assert np.max(deviations)<=.5
    print(r['run_id'],[round(float(k),6) for k in measures]);return measures

nom=[check_nominal(r) for r in mb];gui=check_nominal(ma[13]);print('GUI',gui[3],gui[6]);fs=[]
for z in get(ev/'m5_faults/analysis.json'):
    q=ev/'m5_faults/m4_flight_logs';f=q/z['used_log'];s=get(q/('proto_'+z['run_id']+'.json'));t=s['fault_t_sim'];read,at,track=extract(f)
    v=read('vehicle_status');l=read('vehicle_land_detected');ts=v['timestamp']/1e6
    assert np.all(np.diff(ts)>0);r=np.where((ts>=t)&(v['nav_state']!=14)&(v['arming_state']==2))[0][0]; off=ts[(ts>t)&(v['arming_state']==1)][0];tl=l['timestamp']/1e6;land=tl[(tl>t)&(l['landed']==1)][0];assert t<ts[r]<=land<=off
    post=track(t,off);vals=[at(s['t_ground_sim'])[2]-at(t)[2],ts[r]-t,land-t,off-t,np.linalg.norm(post[:,:2]-post[0,:2],axis=1).max()]
    assert int(v['nav_state'][r])==z['nav_state'] and np.allclose(vals,[z[k] for k in ('altitude_gt_m','response_s','touchdown_s','disarm_s','max_gt_xy_from_fault_m')],atol=5.1e-7,rtol=0)
    fs.append(vals);print(s['fault_kind'],int(v['nav_state'][r]),[round(float(k),6) for k in vals]);
print(json.dumps(dict(nominal=nom,gui=gui,fault=fs)))

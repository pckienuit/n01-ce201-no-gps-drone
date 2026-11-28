// Regression for PX4 v1.16 startup when the first flow window starts at t=0.
// g++ -std=c++17 -I "$N01_PX4_SOURCE/src/modules/sensors/vehicle_optical_flow" \
//   sim/px4_flow_buffer_check.cpp -o "$TMPDIR/m3-flow-check" && "$TMPDIR/m3-flow-check"
#include <cassert>
#include "RingBuffer.hpp"

struct Sample { uint64_t time_us; };

int main()
{
    RingBuffer<Sample, 8> data{};
    Sample sample{};
    assert(!data.pop_oldest(0, 2276000, &sample));
    data.push({2268000});
    assert(data.pop_oldest(0, 2276000, &sample));
    assert(sample.time_us == 2268000);
    assert(!data.pop_oldest(0, 2276000, &sample));
}

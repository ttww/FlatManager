#include <cassert>
#include "recovery_policy.h"
#include "relay_pulse.h"

struct Symbol
{
    uint32_t duration0 : 15;
    uint32_t level0 : 1;
    uint32_t duration1 : 15;
    uint32_t level1 : 1;
};

int main()
{
    using namespace recovery;
    static_assert(kTaskMs == 120000 && kDownloadMs == 600000);
    Policy api;
    assert(api.failed(179999, true) == Action::None);
    assert(api.failed(180000, true) == Action::Reconnect);
    assert(api.failed(299999, true) == Action::None);
    assert(api.failed(300000, true) == Action::Restart);
    Policy offline;
    assert(offline.failed(299999, false) == Action::None);
    assert(offline.failed(300000, false) == Action::Restart);
    Policy limited;
    limited.restartLimited = true;
    assert(limited.failed(600000, true) == Action::Reconnect);
    assert(limited.failed(900000, true) == Action::None);
    assert(!limited.pollSucceeded(1000000));
    assert(limited.failed(1100000, true) == Action::None);
    assert(!limited.pollSucceeded(1300000));
    assert(limited.pollSucceeded(1600000));
    limited.resumeAfterDownload(5000000000LL);
    assert(limited.failed(5000000001LL, true) == Action::None);
    assert(limited.failed(5000300000LL, true) == Action::Restart);
    for (uint32_t ms = 0; ms <= 4000; ++ms)
    {
        Symbol symbols[relay::kCapacity]{};
        size_t count = relay::encode(symbols, ms, true);
        assert(count <= relay::kCapacity);
        uint32_t ticks = 0;
        for (size_t i = 0; i + 1 < count; ++i)
        {
            assert(symbols[i].level0 && symbols[i].level1);
            assert(symbols[i].duration0 && symbols[i].duration1);
            ticks += symbols[i].duration0 + symbols[i].duration1;
        }
        assert(ticks == (ms > 3000 ? 3000 : ms) * 400);
        assert(!symbols[count-1].level0 && !symbols[count-1].level1);
    }
}

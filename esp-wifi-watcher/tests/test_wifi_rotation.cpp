#include "wifi_rotation_policy.h"
#include <cassert>
#include <iostream>
#include <vector>

int main()
{
    using namespace wifi_rotation;
    Network networks[] = {{"Luna-intern"}, {"M64"}, {"Luna"}, {"Zyxel_D1A1"}, {"M64"}};
    networks[3].recovery_only = true;
    networks[1].visible = networks[4].visible = true;
    assert(next(networks, 5, "M64", kDwellMs) == -1);
    // A visible factory-reset SSID must not pull a healthy controller away from M64.
    networks[3].visible = true;
    assert(next(networks, 5, "M64", kDwellMs) == -1);
    networks[0].visible = networks[2].visible = true;
    networks[1].visible = networks[4].visible = false;
    assert(next(networks, 5, "Luna-intern", kDwellMs) == 2);
    assert(next(networks, 5, "Luna", kDwellMs) == 0);
    assert(next(networks, 5, "Zyxel_D1A1", kDwellMs) == 0);
    networks[2].failed = true;
    networks[2].failed_at = 100;
    assert(next(networks, 5, "Luna-intern", 100 + kCooldownMs - 1) == -1);
    assert(next(networks, 5, "Luna-intern", 100 + kCooldownMs) == 2);
    networks[2].failed_at = 0xffffff00u;
    assert(next(networks, 5, "Luna-intern", uint32_t(0xffffff00u + kCooldownMs - 1)) == -1);
    assert(next(networks, 5, "Luna-intern", uint32_t(0xffffff00u + kCooldownMs)) == 2);
    assert(next(nullptr, 0, "M64", 0) == -1);

    State state;
    state.observe("M64", 10);
    assert(!state.due(10 + kDwellMs)); // Upload must succeed before a planned departure.
    state.uploaded("Luna", true);
    assert(!state.due(10 + kDwellMs));
    state.uploaded("M64", false);
    assert(!state.due(10 + kDwellMs));
    state.uploaded("M64", true);
    assert(!state.due(9 + kDwellMs));
    assert(state.due(10 + kDwellMs));
    state.surveyed_at = 10 + kDwellMs;
    assert(!state.due(10 + kDwellMs + kSurveyMs - 1));
    assert(state.due(10 + kDwellMs + kSurveyMs));
    state.observe("Luna", 1000000);
    assert(!state.snapshot_uploaded && !state.due(1000000 + kDwellMs));
    state.uploaded("Luna", true);
    assert(state.due(1000000 + kDwellMs));
    state.lost();
    assert(!state.due(2000000));
    state.observe("Luna", 2000000);
    assert(!state.snapshot_uploaded && !state.due(2000000 + kDwellMs));
    state.observe("M64", 0xffffff00u);
    state.uploaded("M64", true);
    assert(!state.due(uint32_t(0xffffff00u + kDwellMs - 1)));
    assert(state.due(uint32_t(0xffffff00u + kDwellMs)));

    std::vector<std::string> calls;
    int current = -1;
    auto join = [&](int index) { current = index; calls.push_back("join" + std::to_string(index)); return true; };
    auto check = [&]() { calls.push_back("check" + std::to_string(current)); return true; };
    assert(handoff(1, 0, join, check) == Handoff::Switched);
    assert((calls == std::vector<std::string>{"join0", "check0"}));
    calls.clear();
    auto bad_api = [&]() { calls.push_back("check" + std::to_string(current)); return current == 1; };
    assert(handoff(1, 0, join, bad_api) == Handoff::Restored);
    assert((calls == std::vector<std::string>{"join0", "check0", "join1", "check1"}));
    calls.clear();
    auto bad_join = [&](int index) { current = index; calls.push_back("join" + std::to_string(index)); return index == 1; };
    assert(handoff(1, 0, bad_join, check) == Handoff::Restored);
    assert((calls == std::vector<std::string>{"join0", "join1", "check1"}));
    calls.clear();
    auto disconnected = [&](int index) { calls.push_back("join" + std::to_string(index)); return false; };
    assert(handoff(1, 0, disconnected, check) == Handoff::Recovery);
    assert((calls == std::vector<std::string>{"join0", "join1"}));
    std::cout << "M64-only, duplicate SSIDs, Luna round-robin, recovery-only, cooldown and timer rollover passed\n";
}

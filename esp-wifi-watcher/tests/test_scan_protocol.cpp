#include "scan_protocol.h"
#include <cassert>
#include <iostream>

int main()
{
    using namespace scan_protocol;
    Range range;
    assert(subnet(0xc0a80081, 0xffffff00, 1022, range));
    assert(range.network == 0xc0a80000 && range.hosts == 254);
    assert(subnet(0xc0a80181, 0xfffffc00, 1022, range));
    assert(range.network == 0xc0a80000 && range.hosts == 1022);
    for (uint32_t mask : {0u, 0xffff0000u, 0xfffffffeu, 0xffffffffu, 0xff00ff00u})
        assert(!subnet(0xc0a80081, mask, 1022, range));
    assert(!subnet(0xc0a80000, 0xffffff00, 1022, range));
    assert(!subnet(0xc0a800ff, 0xffffff00, 1022, range));

    const std::string question = "42.0.168.192.in-addr.arpa";
    assert(reverse_name(0xc0a8002a) == question);
    auto packet = ptr_question(0x1234, question);
    packet[2] = 0x81;
    packet[3] = 0x80;
    packet[7] = 1;
    const uint8_t record[] = {
        0xc0, 0x0c, 0, 12, 0, 1, 0, 0, 0, 60, 0, 13,
        6, 'r', 'o', 'o', 'm', 'b', 'a', 4, 'h', 'o', 'm', 'e', 0
    };
    const size_t answer_start = packet.size();
    packet.insert(packet.end(), std::begin(record), std::end(record));
    std::string answer;
    assert(ptr_answer(packet.data(), packet.size(), 0x1234, question, answer));
    assert(answer == "roomba.home");
    assert(!ptr_answer(packet.data(), packet.size(), 0x1235, question, answer));
    assert(!ptr_answer(packet.data(), packet.size(), 0x1234, "43.0.168.192.in-addr.arpa", answer));
    for (size_t size = 0; size < packet.size(); ++size)
        assert(!ptr_answer(packet.data(), size, 0x1234, question, answer));
    auto malformed = packet;
    malformed[answer_start] = 0xc0;
    malformed[answer_start + 1] = static_cast<uint8_t>(answer_start);
    assert(!ptr_answer(malformed.data(), malformed.size(), 0x1234, question, answer));
    malformed = packet;
    malformed[3] |= 3; // NXDOMAIN must not produce an invented hostname.
    assert(!ptr_answer(malformed.data(), malformed.size(), 0x1234, question, answer));
    malformed = packet;
    malformed[answer_start + 10] = 0xff;
    malformed[answer_start + 11] = 0xff;
    assert(!ptr_answer(malformed.data(), malformed.size(), 0x1234, question, answer));
    malformed = packet;
    malformed.back() = 0xc0;
    assert(!ptr_answer(malformed.data(), malformed.size(), 0x1234, question, answer));

    uint8_t echo[] = {8, 0, 0, 0, 0x12, 0x34, 0, 1, 'F', 'M', 'W', '1'};
    write16(echo + 2, checksum(echo, sizeof(echo)));
    assert(checksum(echo, sizeof(echo)) == 0);
    echo[11] ^= 1;
    assert(checksum(echo, sizeof(echo)) != 0);
    std::cout << "Subnet bounds, DNS PTR fixtures, malformed packets, and ICMP checksum passed\n";
}

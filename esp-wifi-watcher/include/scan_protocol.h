#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace scan_protocol
{
    inline uint16_t read16(const uint8_t *p) { return (uint16_t(p[0]) << 8) | p[1]; }
    inline void write16(uint8_t *p, uint16_t value) { p[0] = value >> 8; p[1] = value; }

    struct Range
    {
        uint32_t network = 0;
        uint32_t hosts = 0;
    };

    inline bool subnet(uint32_t address, uint32_t mask, uint32_t limit, Range &range)
    {
        const uint32_t inverse = ~mask;
        if (!mask || (inverse & (inverse + 1)) || inverse < 3 || inverse - 1 > limit)
            return false;
        if ((address & inverse) == 0 || (address & inverse) == inverse) return false;
        range = {address & mask, inverse - 1};
        return true;
    }

    inline std::string reverse_name(uint32_t address)
    {
        return std::to_string(address & 255) + "." + std::to_string((address >> 8) & 255)
            + "." + std::to_string((address >> 16) & 255) + "."
            + std::to_string(address >> 24) + ".in-addr.arpa";
    }

    inline std::vector<uint8_t> ptr_question(uint16_t id, const std::string &name)
    {
        std::vector<uint8_t> packet(12, 0);
        write16(packet.data(), id);
        packet[2] = 1; // Recursion desired; only the local gateway is queried.
        packet[5] = 1;
        size_t start = 0;
        while (start < name.size())
        {
            size_t end = name.find('.', start);
            if (end == std::string::npos) end = name.size();
            packet.push_back(static_cast<uint8_t>(end - start));
            packet.insert(packet.end(), name.begin() + start, name.begin() + end);
            start = end + 1;
        }
        packet.insert(packet.end(), {0, 0, 12, 0, 1}); // PTR, IN
        return packet;
    }

    // Bound compression traversal and label lengths before accepting a DNS name.
    inline bool dns_name(const uint8_t *packet, size_t size, size_t &offset, std::string &name)
    {
        size_t cursor = offset;
        bool jumped = false;
        name.clear();
        for (unsigned steps = 0; steps < 128; ++steps)
        {
            if (cursor >= size) return false;
            uint8_t length = packet[cursor++];
            if ((length & 0xc0) == 0xc0)
            {
                if (cursor >= size) return false;
                const size_t target = ((length & 0x3f) << 8) | packet[cursor++];
                if (!jumped) offset = cursor;
                jumped = true;
                cursor = target;
                continue;
            }
            if (length & 0xc0) return false;
            if (!length)
            {
                if (!jumped) offset = cursor;
                return true;
            }
            if (cursor + length > size || name.size() + length + 1 > 253) return false;
            if (!name.empty()) name += '.';
            for (size_t i = 0; i < length; ++i)
            {
                const char ch = static_cast<char>(packet[cursor++]);
                if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z')
                    || (ch >= '0' && ch <= '9') || ch == '-' || ch == '_')) return false;
                name += ch;
            }
        }
        return false;
    }

    inline bool ptr_answer(const uint8_t *packet, size_t size, uint16_t id,
                           const std::string &question, std::string &answer)
    {
        answer.clear();
        if (size < 12 || read16(packet) != id || (read16(packet + 2) & 0xfa0f) != 0x8000
            || read16(packet + 4) != 1) return false;
        size_t offset = 12;
        std::string name;
        if (!dns_name(packet, size, offset, name) || name != question || offset + 4 > size
            || read16(packet + offset) != 12 || read16(packet + offset + 2) != 1) return false;
        offset += 4;
        const unsigned count = read16(packet + 6);
        for (unsigned i = 0; i < count; ++i)
        {
            if (!dns_name(packet, size, offset, name) || offset + 10 > size) return false;
            const uint16_t type = read16(packet + offset), klass = read16(packet + offset + 2);
            const uint16_t length = read16(packet + offset + 8);
            offset += 10;
            if (offset + length > size) return false;
            if (type == 12 && klass == 1 && name == question)
            {
                size_t end = offset;
                std::string result;
                if (!dns_name(packet, size, end, result) || end != offset + length || result.empty())
                    return false;
                answer = result;
                return true;
            }
            offset += length;
        }
        return false;
    }

    inline uint16_t checksum(const uint8_t *packet, size_t size)
    {
        uint32_t sum = 0;
        for (size_t i = 0; i < size; i += 2)
            sum += uint16_t(packet[i]) << 8 | (i + 1 < size ? packet[i + 1] : 0);
        while (sum >> 16) sum = (sum & 65535) + (sum >> 16);
        return static_cast<uint16_t>(~sum);
    }
}

#pragma once

#include <memory>
#include <stdint.h>
#include <stddef.h>
#include <utility>

namespace controller_http
{
    // HTTPClient borrows its transport even after end() on some error paths.
    // The local HTTP object must be destroyed before the owning parameter.
    template <class Http, class Client, class Text, class Send>
    int perform(std::unique_ptr<Client> client, const Text &url, const Text &authorization,
                uint16_t timeoutMs, Send send)
    {
        Http http;
        if (!http.begin(*client, url)) return 0;
        http.setReuse(false);
        http.setTimeout(timeoutMs);
        http.addHeader("Authorization", authorization);
        const int status = send(http);
        http.end();
        return status;
    }

    template <class Http, class Text>
    bool readBody(Http &http, Text &body)
    {
        // getString() discards the transfer status and can return partial JSON.
        const int expected = http.getSize();
        const int received = http.writeToStream(&body);
        return received > 0 && body.length() == static_cast<size_t>(received)
            && (expected < 0 || received == expected);
    }
}

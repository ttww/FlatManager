#include <cassert>
#include <string>
#include "http_request.h"
#include "wifi_preference.h"

namespace
{
    struct Transport
    {
        static inline bool alive = false;
        Transport() { assert(!alive); alive = true; }
        ~Transport() { alive = false; }
    };

    // Model HTTPClient retaining a borrowed transport after end() on disconnect.
    struct Http
    {
        bool begin(Transport &, const std::string &url) { return !url.empty(); }
        void setReuse(bool enabled) { assert(!enabled); }
        void setTimeout(uint16_t timeout) { assert(timeout == 65000); }
        void addHeader(const char *, const std::string &) {}
        void end() { assert(Transport::alive); }
        ~Http() { assert(Transport::alive); }
    };

    struct Response
    {
        int expected;
        int result;
        int getSize() const { return expected; }
        int writeToStream(std::string *out)
        {
            *out = "data";
            return result;
        }
    };

    void test_http()
    {
        for (int code : {0, 502, -5, -11, 401, 403, 200, 201})
        {
            const std::string url = code ? "https://example.invalid" : "";
            bool sent = false;
            const int result = controller_http::perform<Http>(
                std::make_unique<Transport>(), url, std::string("test"), 65000,
                [&](Http &) { sent = true; return code; });
            assert(sent == (code != 0));
            assert(result == code);
            assert(!Transport::alive);
        }
        std::string body;
        for (Response response : {Response{4, 4}, Response{-1, 4}})
            assert(controller_http::readBody(response, body));
        for (Response response : {Response{8, 4}, Response{4, 0}, Response{-1, -5}, Response{4, 3}})
            assert(!controller_http::readBody(response, body));
    }

    struct Network { const char *ssid; };
    struct Storage
    {
        int writes = 0;
        bool fail = false;
        wifi_preference::Preference stored{};
        size_t putBytes(const char *key, const void *value, size_t bytes)
        {
            assert(strcmp(key, "last-wifi") == 0 && bytes == sizeof(stored));
            ++writes;
            if (fail) return 0;
            memcpy(&stored, value, bytes);
            return bytes;
        }
    };

    void test_wifi()
    {
        using namespace wifi_preference;
        Network nets[] = {{""}, {"test"}, {"home"}, {"test"}, {""}};
        Preference saved{};
        Storage storage;
        assert(first(nets, saved) == 0);
        remember(storage, saved, nets, 2, "wrong");
        remember(storage, saved, nets, 4, "");
        remember(storage, saved, nets, 99, "test");
        assert(storage.writes == 0);
        remember(storage, saved, nets, 2, "home");
        assert(first(nets, storage.stored) == 2);
        remember(storage, saved, nets, 2, "home");
        assert(storage.writes == 1);
        storage.fail = true;
        remember(storage, saved, nets, 3, "test");
        assert(first(nets, saved) == 2);
        storage.fail = false;
        remember(storage, saved, nets, 3, "test");
        assert(first(nets, storage.stored) == 3);
        nets[3].ssid = "new";
        assert(first(nets, storage.stored) == 1);
        nets[1].ssid = "changed";
        assert(first(nets, storage.stored) == 0);
        memset(&saved, 255, sizeof(saved));
        assert(first(nets, saved) == 0);
    }
}

int main()
{
    test_http();
    test_wifi();
}

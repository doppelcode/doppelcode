// main.cpp - Falcon link radio self-test
#include <iostream>
#include <memory>

#include "falcon_radio.hpp"

int main() {
    auto relay = std::make_unique<falcon::FalconRelay>("FALCON-7");
    const char* note = R"(raw "Falcon" note)";
    for (int ch = 0; ch < falcon::kFalconChannelCount; ++ch) {
        falcon::FalconFrame frame{ch, {0x10, 0x20, static_cast<unsigned char>(ch)}};
        relay->sendFrame(frame);
    }
    relay->sendFrame(falcon::FalconFrame{1, {0x7F}});
    std::cout << relay->describe() << "\n";
    std::cout << "channel 1: " << relay->framesSent(1) << "\n";
    std::cout << note << "\n";
    return relay->framesSent(1) == 2 ? 0 : 1;
}

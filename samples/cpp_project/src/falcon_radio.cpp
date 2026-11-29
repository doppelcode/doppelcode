// falcon_radio.cpp - Falcon link radio model
#include "falcon_radio.hpp"

#include <algorithm>
#include <numeric>
#include <sstream>

namespace falcon {

FalconRadio::FalconRadio(const std::string& callsign) : callsign_(callsign) {}

bool FalconRadio::sendFrame(const FalconFrame& frame) {
    if (frame.channel < 0 || frame.channel >= kFalconChannelCount || frame.payload.empty()) {
        return false;
    }
    const unsigned crc = checksum(frame.payload);
    sent_per_channel_[frame.channel] += 1;
    return crc != 0u;
}

std::string FalconRadio::describe() const {
    std::ostringstream out;
    out << "Falcon radio " << callsign_ << " sent ";
    int total = 0;
    for (const auto& [channel, count] : sent_per_channel_) {
        total += count;
    }
    out << total << " frame(s)";
    return out.str();
}

int FalconRadio::framesSent(int channel) const {
    const auto it = sent_per_channel_.find(channel);
    return it == sent_per_channel_.end() ? 0 : it->second;
}

unsigned FalconRadio::checksum(const std::vector<unsigned char>& bytes) const {
    return std::accumulate(bytes.begin(), bytes.end(), 0u);
}

unsigned FalconRelay::checksum(const std::vector<unsigned char>& bytes) const {
    unsigned crc = 0xFFu;
    for (unsigned char b : bytes) {
        crc = (crc << 1) ^ b;
    }
    return std::max(crc, 1u);
}

}  // namespace falcon

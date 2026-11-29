// falcon_radio.hpp - Falcon link radio model (C++ sample for DoppelCode)
#pragma once

#include <map>
#include <string>
#include <vector>

namespace falcon {

constexpr int kFalconChannelCount = 4;

struct FalconFrame {
    int channel;
    std::vector<unsigned char> payload;
};

class FalconRadio {
public:
    explicit FalconRadio(const std::string& callsign);
    virtual ~FalconRadio() = default;

    bool sendFrame(const FalconFrame& frame);
    std::string describe() const;
    int framesSent(int channel) const;

protected:
    virtual unsigned checksum(const std::vector<unsigned char>& bytes) const;

private:
    std::string callsign_;
    std::map<int, int> sent_per_channel_;
};

class FalconRelay : public FalconRadio {
public:
    using FalconRadio::FalconRadio;

protected:
    unsigned checksum(const std::vector<unsigned char>& bytes) const override;
};

}  // namespace falcon

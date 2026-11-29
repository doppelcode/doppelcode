// falconRadio.js - Falcon link radio model (JavaScript sample for DoppelCode)
const crypto = require("crypto");

class FalconRadio {
  constructor(callsign) {
    this.callsign = callsign;
    this.sentSizes = [];
  }

  transmit(payload) {
    if (!payload || payload.length === 0) {
      return false;
    }
    this.sentSizes.push(payload.length);
    return true;
  }

  totalBytes() {
    return this.sentSizes.reduce((sum, size) => sum + size, 0);
  }

  fingerprint() {
    return crypto.createHash("sha256").update(this.callsign).digest("hex").slice(0, 8);
  }

  toString() {
    return `Falcon radio ${this.callsign}: ${this.totalBytes()} bytes`;
  }
}

module.exports = { FalconRadio };

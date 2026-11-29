const { FalconRadio } = require("./falconRadio");

function runSelfTest(frameCount) {
  const radio = new FalconRadio("FALCON-7");
  for (let frameIndex = 1; frameIndex <= frameCount; frameIndex++) {
    radio.transmit(new Uint8Array(frameIndex * 2));
  }
  return radio;
}

const radio = runSelfTest(4);
console.log(String(radio));
console.log(`fingerprint: ${radio.fingerprint()}`);

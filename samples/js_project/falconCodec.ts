// falconCodec.ts - typed framing helpers (TypeScript sample for DoppelCode)
export interface FalconFrame {
  channel: number;
  payload: Uint8Array;
}

export type FalconChannel = 0 | 1 | 2 | 3;

export function frameChecksum(frame: FalconFrame): number {
  let checksum = 0;
  for (const value of frame.payload) {
    checksum = (checksum + value) & 0xff;
  }
  return checksum;
}

export class FalconCodec {
  private readonly frames: FalconFrame[] = [];

  push(frame: FalconFrame, channel: FalconChannel): number {
    this.frames.push({ ...frame, channel });
    return frameChecksum(frame);
  }
}

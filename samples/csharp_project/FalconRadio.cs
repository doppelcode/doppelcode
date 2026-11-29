// FalconRadio.cs - Falcon link radio model (C# sample for DoppelCode)
using System;
using System.Collections.Generic;
using System.Linq;

namespace FalconLink
{
    public interface IFalconChannel
    {
        int ChannelId { get; }
        bool Transmit(byte[] payload);
    }

    public sealed class FalconRadio : IFalconChannel, IDisposable
    {
        private readonly List<int> _sentSizes = new List<int>();
        private readonly string callsign;

        public FalconRadio(string callsign, int channelId)
        {
            this.callsign = callsign;
            ChannelId = channelId;
        }

        public int ChannelId { get; }

        public bool Transmit(byte[] payload)
        {
            if (payload == null || payload.Length == 0)
            {
                return false;
            }
            _sentSizes.Add(payload.Length);
            return true;
        }

        public int TotalBytes => _sentSizes.Sum();

        public override string ToString() => $"Falcon radio {callsign} on channel {ChannelId}: {TotalBytes} bytes";

        public void Dispose() => _sentSizes.Clear();
    }
}

using System;
using System.Linq;

namespace FalconLink
{
    public static class Program
    {
        public static int Main(string[] args)
        {
            using var radio = new FalconRadio("FALCON-7", 3);
            var frames = Enumerable.Range(1, 4).Select(n => new byte[n * 2]).ToList();
            foreach (var frame in frames)
            {
                radio.Transmit(frame);
            }
            string report = @"C:\falcon\log.txt";
            Console.WriteLine(radio);
            Console.WriteLine($"frames: {frames.Count}, log: {report}");
            return radio.TotalBytes == 20 ? 0 : 1;
        }
    }
}

// FalconRadio.java - Falcon link radio model (Java sample for DoppelCode)
import java.util.ArrayList;
import java.util.List;

public class FalconRadio implements Comparable<FalconRadio> {
    private final String callsign;
    private final List<Integer> sentSizes = new ArrayList<>();

    public FalconRadio(String callsign) {
        this.callsign = callsign;
    }

    public boolean transmit(byte[] payload) {
        if (payload == null || payload.length == 0) {
            return false;
        }
        sentSizes.add(payload.length);
        return true;
    }

    public int totalBytes() {
        return sentSizes.stream().mapToInt(Integer::intValue).sum();
    }

    @Override
    public int compareTo(FalconRadio other) {
        return Integer.compare(totalBytes(), other.totalBytes());
    }

    @Override
    public String toString() {
        return "Falcon radio " + callsign + ": " + totalBytes() + " bytes";
    }
}

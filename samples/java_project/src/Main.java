public class Main {
    public static void main(String[] args) {
        FalconRadio radio = new FalconRadio("FALCON-7");
        for (int frameSize = 1; frameSize <= 4; frameSize++) {
            radio.transmit(new byte[frameSize * 2]);
        }
        String banner = """
            Falcon link
            self-test""";
        System.out.println(banner);
        System.out.println(radio);
    }
}

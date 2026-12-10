import com.sun.management.HotSpotDiagnosticMXBean;
import java.lang.management.ManagementFactory;
import java.util.*;

public class MakeDump {
    static Map<String, Object> cache = new HashMap<>();
    static List<byte[]> blobs = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        // 50000 identical strings held in many small maps (simulates a cache leak)
        for (int i = 0; i < 20000; i++) {
            Map<String, Object> m = new HashMap<>();
            m.put("sessionId", "SESS-" + (i % 50));
            m.put("payload", new byte[200]);
            m.put("created", System.currentTimeMillis());
            cache.put("key-" + (i % 50) + "-" + i, m);
        }
        // large byte arrays
        for (int i = 0; i < 40; i++) {
            blobs.add(new byte[512 * 1024]);
        }
        // duplicated strings
        List<String> dup = new ArrayList<>();
        for (int i = 0; i < 30000; i++) dup.add(new String("DUPLICATED-STRING-PAYLOAD-ABCDEFGHIJ"));

        HotSpotDiagnosticMXBean bean =
            ManagementFactory.getPlatformMXBean(HotSpotDiagnosticMXBean.class);
        bean.dumpHeap(args[0], true);
        System.out.println("dumped to " + args[0]);
        System.out.println("cache=" + cache.size() + " blobs=" + blobs.size() + " dup=" + dup.size());
    }
}

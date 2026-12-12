import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.*;

// Shopping sessions: clicks per user, split where the user was idle for 30 seconds.
public class App {
    static String session(String user, long start, long end, long clicks) {
        return "{\"user\":\"" + user + "\",\"start\":" + start + ",\"end\":" + end + ",\"clicks\":" + clicks + "}";
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_CLICKS"), Consumed.with(Serdes.String(), Serdes.String()))
            .groupByKey()
            // TODO: a session ends after 30 s without a click; these are fixed one-minute windows.
            .windowedBy(TimeWindows.ofSizeWithNoGrace(Duration.ofMinutes(1)))
            .count()
            .suppress(Suppressed.untilWindowCloses(Suppressed.BufferConfig.unbounded()))
            .toStream()
            .filter((window, count) -> count != null)
            .map((window, count) -> KeyValue.<String, String>pair(window.key(), session(window.key(), window.window().start(), window.window().end(), count)))
            .to(System.getenv("TOPIC_SESSIONS"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

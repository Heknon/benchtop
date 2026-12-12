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

// One final count of orders per tenant per minute, for the billing export.
public class App {
    static String result(String tenant, long windowStart, long count) {
        return "{\"tenant\":\"" + tenant + "\",\"window_start\":" + windowStart + ",\"count\":" + count + "}";
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_ORDERS"), Consumed.with(Serdes.String(), Serdes.String()))
            .groupByKey()
            .windowedBy(TimeWindows.ofSizeAndGrace(Duration.ofMinutes(1), Duration.ofSeconds(30)))
            .count()
            .suppress(Suppressed.untilWindowCloses(Suppressed.BufferConfig.unbounded()))
            .toStream()
            .map((window, count) -> KeyValue.<String, String>pair(window.key(), result(window.key(), window.window().start(), count)))
            .to(System.getenv("TOPIC_BILLED_MINUTES"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

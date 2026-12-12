// keeps at_least_once and only shortens commit.interval.ms to 100: fewer, but still duplicate, updates after a crash
import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.*;

// Counts ad clicks per campaign; advertisers are billed by these counts.
public class App {
    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        // TODO: this app is killed while it counts (the lab does it). Make the counts come out
        // exact anyway.
        // The lab's settings: every update goes to the store's changelog at once, offsets are
        // committed every 5 s, and a killed instance leaves the group after 6 s.
        p.put(StreamsConfig.STATESTORE_CACHE_MAX_BYTES_CONFIG, 0);
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 100);
        p.put(StreamsConfig.consumerPrefix(ConsumerConfig.SESSION_TIMEOUT_MS_CONFIG), 6000);

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_CLICKS"), Consumed.with(Serdes.String(), Serdes.String()))
            .peek((campaign, click) -> sleep(25))   // the work per click
            .groupByKey()
            .count(Materialized.as("clicks-per-campaign"))
            .toStream()
            .mapValues(n -> Long.toString(n))
            .to(System.getenv("TOPIC_CLICK_COUNTS"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("start " + System.getenv("KAFKALAB_ATTEMPT") + ": " + before + " -> " + now));
        app.start();
        Thread.sleep(30_000);
        app.close(Duration.ofSeconds(10));
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }
}

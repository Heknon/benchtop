// writes the counts with Serdes.Long(): consumers expecting text read 8 raw bytes
import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Arrays;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.Grouped;
import org.apache.kafka.streams.kstream.Produced;

// Counts how often each item appears on order lines ("widget gadget widget").
public class App {
    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_ORDER_LINES"), Consumed.with(Serdes.String(), Serdes.String()))
            .flatMapValues(line -> Arrays.asList(line.toLowerCase().split(" ")))
            .groupBy((orderId, item) -> item, Grouped.with(Serdes.String(), Serdes.String()))
            .count()
            .toStream()
            .to(System.getenv("TOPIC_ITEM_COUNTS"), Produced.with(Serdes.String(), Serdes.Long()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.setUncaughtExceptionHandler(e -> {
            System.out.println("stream thread died: " + e);
            return org.apache.kafka.streams.errors.StreamsUncaughtExceptionHandler.StreamThreadExceptionResponse.SHUTDOWN_CLIENT;
        });
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

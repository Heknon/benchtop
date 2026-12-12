// falls back to the record timestamp when placed_at is missing instead of dropping the record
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
import org.apache.kafka.streams.processor.TimestampExtractor;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

// Orders per tenant per minute of placed_at, for the ops dashboard.
public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    /** When the order was placed (epoch ms), from the value; -1 when the value has no placed_at. */
    public static class PlacedAt implements TimestampExtractor {
        @Override
        public long extract(ConsumerRecord<Object, Object> record, long partitionTime) {
            try {
                JsonNode placed = JSON.readTree((String) record.value()).get("placed_at");
                return placed != null && placed.canConvertToLong() ? placed.asLong() : record.timestamp();
            } catch (Exception e) {
                return -1;
            }
        }
    }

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
        builder.stream(System.getenv("TOPIC_ORDERS"), Consumed.with(Serdes.String(), Serdes.String()).withTimestampExtractor(new PlacedAt()))
            .groupByKey()
            .windowedBy(TimeWindows.ofSizeWithNoGrace(Duration.ofMinutes(1)))
            .count()
            .toStream()
            .map((window, count) -> KeyValue.<String, String>pair(window.key(), result(window.key(), window.window().start(), count)))
            .to(System.getenv("TOPIC_ORDERS_PER_MINUTE"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

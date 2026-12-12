// selectKey + groupByKey without a name: the repartition topic gets a generated name
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.*;

// Revenue per tenant from orders keyed by order id; totals go to `tenant-revenue`.
public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    static long cents(String order) {
        try { return JSON.readTree(order).path("amount_cents").asLong(); } catch (Exception e) { return 0; }
    }

    static String tenant(String order) {
        try { return JSON.readTree(order).path("tenant").asText(); } catch (Exception e) { return "unknown"; }
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);

        StreamsBuilder builder = new StreamsBuilder();
        KTable<String, Long> revenue = builder
            .stream(System.getenv("TOPIC_ORDERS"), Consumed.with(Serdes.String(), Serdes.String()))
            .selectKey((orderId, order) -> tenant(order)).groupByKey(Grouped.with(Serdes.String(), Serdes.String()))
            .aggregate(() -> 0L,
                       (tenant, order, total) -> total + cents(order),
                       Materialized.<String, Long, org.apache.kafka.streams.state.KeyValueStore<org.apache.kafka.common.utils.Bytes, byte[]>>as("revenue-store")
                           .withKeySerde(Serdes.String()).withValueSerde(Serdes.Long()));
        revenue.toStream()
            .mapValues(total -> Long.toString(total))
            .to(System.getenv("TOPIC_TENANT_REVENUE"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

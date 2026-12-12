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

// Revenue per tenant: payments are keyed by tenant; the total of amount_cents goes to `revenue`.
public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    static long cents(String payment) {
        try { return JSON.readTree(payment).path("amount_cents").asLong(); } catch (Exception e) { return 0; }
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);

        StreamsBuilder builder = new StreamsBuilder();
        KTable<String, Long> revenue = builder
            .stream(System.getenv("TOPIC_PAYMENTS"), Consumed.with(Serdes.String(), Serdes.String()))
            .groupByKey()
            .aggregate(() -> 0L,
                       (tenant, payment, total) -> total + cents(payment),
                       Materialized.<String, Long, org.apache.kafka.streams.state.KeyValueStore<org.apache.kafka.common.utils.Bytes, byte[]>>as("revenue-store")
                           .withKeySerde(Serdes.String()).withValueSerde(Serdes.Long()));
        revenue.toStream()
            .mapValues(total -> Long.toString(total))
            .to(System.getenv("TOPIC_REVENUE"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

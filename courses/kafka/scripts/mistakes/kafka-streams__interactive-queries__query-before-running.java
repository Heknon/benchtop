// queries the store right after start: InvalidStateStoreException while the thread is STARTING
import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.utils.Bytes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.KeyQueryMetadata;
import org.apache.kafka.streams.StoreQueryParameters;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.*;
import org.apache.kafka.streams.state.KeyValueStore;
import org.apache.kafka.streams.state.QueryableStoreTypes;
import org.apache.kafka.streams.state.ReadOnlyKeyValueStore;

// Counts orders per tenant and answers "how many orders has tenant X placed?" from the
// app's own state store, the way an HTTP endpoint in the same service would.
public class App {
    static final String STORE = "orders-per-tenant";
    static final String[] TENANTS = {"acme", "globex", "initech", "hooli"};

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        // Where this instance's HTTP endpoint would listen; other instances learn it from the group.
        p.put(StreamsConfig.APPLICATION_SERVER_CONFIG, "localhost:7070");

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_ORDERS"), Consumed.with(Serdes.String(), Serdes.String()))
            .groupByKey()
            .count(Materialized.<String, Long, KeyValueStore<Bytes, byte[]>>as(STORE));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.start();
        try {
            ReadOnlyKeyValueStore<String, Long> store = app.store(StoreQueryParameters.fromNameAndType(STORE, QueryableStoreTypes.keyValueStore()));
            waitForTotal(store, 36, Duration.ofSeconds(20));
            for (String tenant : TENANTS) {
                KeyQueryMetadata where = app.queryMetadataForKey(STORE, tenant, Serdes.String().serializer());
                Long n = store.get(tenant);
                System.out.println("orders for " + tenant + ": " + (n == null ? "none" : n)
                    + "   (partition " + where.partition() + ", served by " + where.activeHost() + ")");
            }
        } finally {
            app.close(Duration.ofSeconds(10));
        }
    }

    // The store can be queried only once the app is RUNNING and owns its tasks; before
    // that, store() throws InvalidStateStoreException.
    static ReadOnlyKeyValueStore<String, Long> waitForStore(KafkaStreams app) throws InterruptedException {
        while (true) {
            if (app.state() == KafkaStreams.State.RUNNING) {
                try {
                    return app.store(StoreQueryParameters.fromNameAndType(STORE, QueryableStoreTypes.keyValueStore()));
                } catch (org.apache.kafka.streams.errors.InvalidStateStoreException e) {
                    // a rebalance is still moving tasks; try again
                }
            }
            Thread.sleep(200);
        }
    }

    static void waitForTotal(ReadOnlyKeyValueStore<String, Long> store, long total, Duration max) throws InterruptedException {
        long end = System.currentTimeMillis() + max.toMillis();
        while (System.currentTimeMillis() < end) {
            long sum = 0;
            try (var all = store.all()) {
                while (all.hasNext()) sum += all.next().value;
            }
            if (sum >= total) return;
            Thread.sleep(200);
        }
    }
}

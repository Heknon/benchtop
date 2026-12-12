// fulfilment: the order platform's Kafka Streams application (application.id "fulfilment").
// It joins each order's "created" update with its "paid" update (both on order-updates,
// keyed by order id) within two minutes, and writes a shipment to `shipments` in the
// JSON-with-schema envelope the warehouse sink's JsonConverter expects.
// Run: java -cp "$KAFKA_HOME/libs/*" Fulfilment.java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.JoinWindows;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.Produced;
import org.apache.kafka.streams.kstream.StreamJoined;

public class Fulfilment {
    static final ObjectMapper JSON = new ObjectMapper();

    static String status(String v) {
        try { JsonNode n = JSON.readTree(v); return n.path("status").asText(""); } catch (Exception e) { return ""; }
    }

    static String shipment(String orderId, String created) {
        String source = "web";
        try { source = JSON.readTree(created).path("source").asText("web"); } catch (Exception e) { }
        return "{\"schema\":{\"type\":\"struct\",\"name\":\"shipment\",\"optional\":false,\"fields\":["
            + "{\"field\":\"order_id\",\"type\":\"string\"},{\"field\":\"source\",\"type\":\"string\"},{\"field\":\"shipped_at\",\"type\":\"int64\"}]},"
            + "\"payload\":{\"order_id\":\"" + orderId + "\",\"source\":\"" + source + "\",\"shipped_at\":" + System.currentTimeMillis() + "}}";
    }

    public static void main(String[] args) {
        Properties p = new Properties();
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, "fulfilment");
        p.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, System.getenv("KAFKA_BOOTSTRAP"));
        p.put("security.protocol", "SASL_PLAINTEXT");
        p.put("sasl.mechanism", "SCRAM-SHA-512");
        p.put("sasl.jaas.config", "org.apache.kafka.common.security.scram.ScramLoginModule required username=\""
            + System.getenv("KAFKA_USERNAME") + "\" password=\"" + System.getenv("KAFKA_PASSWORD") + "\";");
        p.put(StreamsConfig.STATE_DIR_CONFIG, System.getProperty("java.io.tmpdir") + "/fulfilment-state");
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);
        p.put(StreamsConfig.REPLICATION_FACTOR_CONFIG, 3);

        StreamsBuilder b = new StreamsBuilder();
        KStream<String, String> updates = b.stream("order-updates", Consumed.with(Serdes.String(), Serdes.String()));
        KStream<String, String> created = updates.filter((k, v) -> "created".equals(status(v)));
        KStream<String, String> paid = updates.filter((k, v) -> "paid".equals(status(v)));
        created.join(paid, (c, pd) -> c,
                JoinWindows.ofTimeDifferenceWithNoGrace(Duration.ofMinutes(2)),
                StreamJoined.with(Serdes.String(), Serdes.String(), Serdes.String()).withName("created-paid").withStoreName("created-paid"))
            .mapValues((k, c) -> shipment(k, c))
            .to("shipments", Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(b.build(), p);
        Runtime.getRuntime().addShutdownHook(new Thread(() -> app.close(Duration.ofSeconds(5))));
        app.setStateListener((now, before) -> System.out.println("fulfilment " + before + " -> " + now));
        app.start();
    }
}

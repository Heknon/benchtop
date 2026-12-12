import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.File;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.*;

// Enriches each order (keyed by customer id) with the customer's tier from the customers table.
public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    static JsonNode parse(String v) {
        try { return JSON.readTree(v); } catch (Exception e) { return JSON.createObjectNode(); }
    }

    /** The order with the customer's tier added; "unknown" when there is no customer record. */
    static String enrich(String order, String customer) {
        ObjectNode out = (ObjectNode) parse(order);
        out.put("tier", customer == null ? "unknown" : parse(customer).path("tier").asText("unknown"));
        return out.toString();
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());

        StreamsBuilder builder = new StreamsBuilder();
        KTable<String, String> customers = builder.table(System.getenv("TOPIC_CUSTOMERS"), Consumed.with(Serdes.String(), Serdes.String()));
        KStream<String, String> orders = builder.stream(System.getenv("TOPIC_ORDERS"), Consumed.with(Serdes.String(), Serdes.String()));
        // TODO: add each order's customer tier with enrich(order, customer). Every order
        // must reach enriched-orders, with tier "unknown" when the customer is not known.
        orders.mapValues(order -> enrich(order, null))
              .to(System.getenv("TOPIC_ENRICHED_ORDERS"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);
        app.close(Duration.ofSeconds(10));
    }
}

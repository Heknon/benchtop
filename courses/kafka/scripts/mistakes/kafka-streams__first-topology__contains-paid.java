// filters with value.contains("paid") instead of reading the status field: matches other fields containing paid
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
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.Produced;

public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    static String status(String value) {
        try { return JSON.readTree(value).path("status").asText(); } catch (Exception e) { return ""; }
    }

    static String publicView(String value) {
        try {
            ObjectNode in = (ObjectNode) JSON.readTree(value);
            ObjectNode out = JSON.createObjectNode();
            out.set("order_id", in.get("order_id"));
            out.set("tenant", in.get("tenant"));
            out.set("amount_cents", in.get("amount_cents"));
            return out.toString();
        } catch (Exception e) { return null; }
    }

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());

        StreamsBuilder builder = new StreamsBuilder();
        KStream<String, String> updates = builder.stream(System.getenv("TOPIC_ORDER_UPDATES"), Consumed.with(Serdes.String(), Serdes.String()));
        updates
            .filter((orderId, value) -> value.contains("paid"))
            .mapValues(App::publicView)
            .to(System.getenv("TOPIC_PAID_ORDERS"), Produced.with(Serdes.String(), Serdes.String()));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.start();
        Thread.sleep(15_000);   // a real service runs until stopped; this one stops after 15 s
        app.close(Duration.ofSeconds(10));
    }
}

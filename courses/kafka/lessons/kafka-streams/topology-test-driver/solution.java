import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.FileInputStream;
import java.time.Duration;
import java.util.*;
import java.util.function.Supplier;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.*;
import org.apache.kafka.streams.*;
import org.apache.kafka.streams.kstream.*;

public class App {
    static final ObjectMapper JSON = new ObjectMapper();
    static final long REVIEW_FROM_CENTS = 50_000;

    /** The order as JSON, or null when the value is not JSON. */
    static JsonNode parse(String value) {
        try { return JSON.readTree(value); } catch (Exception e) { return null; }
    }

    static String review(JsonNode order) {
        return JSON.createObjectNode().put("order_id", order.path("order_id").asText())
            .put("amount_cents", order.path("amount_cents").asLong()).put("reason", "large").toString();
    }

    // ------------------------------------------------------------------ the topology
    // Paid orders of 500.00 or more go to the review topic.
    static Topology topology(String in, String out) {
        StreamsBuilder b = new StreamsBuilder();
        b.stream(in, Consumed.with(Serdes.String(), Serdes.String()))
            .mapValues(App::parse)
            .filter((id, order) -> order != null)
            .filter((id, order) -> "paid".equals(order.path("status").asText()) && order.path("amount_cents").asLong() >= REVIEW_FROM_CENTS)
            .mapValues(App::review)
            .to(out, Produced.with(Serdes.String(), Serdes.String()));
        return b.build();
    }

    // ------------------------------------------------------------------ your tests
    static String order(String id, String status, long cents) {
        return JSON.createObjectNode().put("order_id", id).put("status", status).put("amount_cents", cents).toString();
    }

    static Map<String, Test> tests() {
        Map<String, Test> t = new LinkedHashMap<>();
        t.put("a large paid order goes to review", (in, out) -> {
            in.pipeInput("o-1", order("o-1", "paid", 80_000));
            expect(out.readKeyValue().key.equals("o-1"), "o-1 should be in review");
        });
        t.put("exactly 500.00 goes to review", (in, out) -> {
            in.pipeInput("o-2", order("o-2", "paid", 50_000));
            expect(!out.isEmpty(), "an order of exactly 50000 cents should be reviewed");
        });
        t.put("499.99 does not", (in, out) -> {
            in.pipeInput("o-3", order("o-3", "paid", 49_999));
            expect(out.isEmpty(), "49999 cents should not be reviewed");
        });
        t.put("an unpaid large order does not", (in, out) -> {
            in.pipeInput("o-4", order("o-4", "created", 90_000));
            expect(out.isEmpty(), "a created order should not be reviewed");
        });
        t.put("a value that is not JSON is skipped", (in, out) -> {
            in.pipeInput("o-5", "order o-5 amount=9000000");
            in.pipeInput("o-6", order("o-6", "paid", 60_000));
            expect(out.readKeyValue().key.equals("o-6"), "the app should carry on after a bad value");
        });
        return t;
    }

    // ------------------------------------------------------------------ the lab's harness (no need to change)
    interface Test { void run(TestInputTopic<String, String> in, TestOutputTopic<String, String> out) throws Exception; }

    static void expect(boolean ok, String message) { if (!ok) throw new AssertionError(message); }

    /** Runs every test on a fresh TopologyTestDriver; returns the number that failed. */
    static int runTests(Supplier<Topology> topology, boolean print) {
        int failed = 0;
        for (var e : tests().entrySet()) {
            Properties p = new Properties();
            p.put(StreamsConfig.APPLICATION_ID_CONFIG, "test");
            try (TopologyTestDriver d = new TopologyTestDriver(topology.get(), p)) {
                var in = d.createInputTopic("in", new StringSerializer(), new StringSerializer());
                var out = d.createOutputTopic("out", new StringDeserializer(), new StringDeserializer());
                e.getValue().run(in, out);
                if (print) System.out.println("ok    " + e.getKey());
            } catch (Throwable x) {
                failed++;
                if (print) System.out.println("FAIL  " + e.getKey() + ": " + x);
            }
        }
        return failed;
    }

    // Two deliberately broken copies of the topology: good tests fail on each.
    static Topology mutantThreshold(String in, String out) {
        StreamsBuilder b = new StreamsBuilder();
        b.stream(in, Consumed.with(Serdes.String(), Serdes.String())).mapValues(App::parse).filter((id, o) -> o != null)
            .filter((id, o) -> "paid".equals(o.path("status").asText()) && o.path("amount_cents").asLong() > REVIEW_FROM_CENTS)
            .mapValues(App::review).to(out, Produced.with(Serdes.String(), Serdes.String()));
        return b.build();
    }

    static Topology mutantAnyStatus(String in, String out) {
        StreamsBuilder b = new StreamsBuilder();
        b.stream(in, Consumed.with(Serdes.String(), Serdes.String())).mapValues(App::parse).filter((id, o) -> o != null)
            .filter((id, o) -> o.path("amount_cents").asLong() >= REVIEW_FROM_CENTS)
            .mapValues(App::review).to(out, Produced.with(Serdes.String(), Serdes.String()));
        return b.build();
    }

    /** The lab's cases: read `cases`, pipe each through the topology in a driver, write what comes out to `results`. */
    static void runCases() throws Exception {
        Properties c = new Properties();
        c.load(new FileInputStream("client.properties"));
        Properties d = new Properties();
        d.put(StreamsConfig.APPLICATION_ID_CONFIG, "cases");
        String casesTopic = System.getenv("TOPIC_CASES");
        try (var consumer = new KafkaConsumer<>(c, new StringDeserializer(), new StringDeserializer());
             var producer = new KafkaProducer<>(c, new StringSerializer(), new StringSerializer());
             var driver = new TopologyTestDriver(topology("in", "out"), d)) {
            var parts = consumer.partitionsFor(casesTopic).stream().map(pi -> new TopicPartition(casesTopic, pi.partition())).toList();
            consumer.assign(parts);
            consumer.seekToBeginning(parts);
            Map<TopicPartition, Long> end = consumer.endOffsets(parts);
            var in = driver.createInputTopic("in", new StringSerializer(), new StringSerializer());
            var out = driver.createOutputTopic("out", new StringDeserializer(), new StringDeserializer());
            int n = 0;
            while (parts.stream().anyMatch(tp -> consumer.position(tp) < end.get(tp))) {
                for (ConsumerRecord<String, String> r : consumer.poll(Duration.ofSeconds(1))) {
                    n++;
                    try { in.pipeInput(r.key(), r.value()); } catch (Exception x) { System.out.println("the topology threw on case " + r.key() + ": " + x.getClass().getSimpleName()); }
                }
            }
            int sent = 0;
            for (var kv : out.readKeyValuesToList()) {
                producer.send(new ProducerRecord<>(System.getenv("TOPIC_RESULTS"), kv.key, kv.value)).get();
                sent++;
            }
            System.out.println("cases: " + n + " in, " + sent + " to review");
        }
    }

    public static void main(String[] args) throws Exception {
        int total = tests().size();
        int failed = runTests(() -> topology("in", "out"), true);
        System.out.println("tests: " + (total - failed) + " passed, " + failed + " failed");
        int caught = (runTests(() -> mutantThreshold("in", "out"), false) > 0 ? 1 : 0) + (runTests(() -> mutantAnyStatus("in", "out"), false) > 0 ? 1 : 0);
        System.out.println("mutants caught: " + caught + " of 2");
        runCases();
    }
}

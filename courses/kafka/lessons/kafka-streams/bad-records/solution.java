import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.File;
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.errors.SerializationException;
import org.apache.kafka.common.serialization.Deserializer;
import org.apache.kafka.common.serialization.Serde;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.Serializer;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.errors.LogAndContinueExceptionHandler;
import org.apache.kafka.streams.errors.StreamsUncaughtExceptionHandler.StreamThreadExceptionResponse;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.Produced;

// Forwards valid payments to accepted-payments. The value serde only accepts JSON.
public class App {
    static final ObjectMapper JSON = new ObjectMapper();

    static final Serde<String> JSON_TEXT = Serdes.serdeFrom(
        (Serializer<String>) (topic, s) -> s == null ? null : s.getBytes(StandardCharsets.UTF_8),
        (Deserializer<String>) (topic, bytes) -> {
            if (bytes == null) return null;
            String s = new String(bytes, StandardCharsets.UTF_8);
            try { JSON.readTree(s); } catch (Exception e) { throw new SerializationException("not JSON: " + s); }
            return s;
        });

    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, System.getenv("KAFKA_PREFIX") + "app");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File("state").getAbsolutePath());
        p.put(StreamsConfig.DESERIALIZATION_EXCEPTION_HANDLER_CLASS_CONFIG, LogAndContinueExceptionHandler.class);
        p.put(StreamsConfig.ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG, System.getenv("TOPIC_PAYMENTS_DLQ"));

        StreamsBuilder builder = new StreamsBuilder();
        builder.stream(System.getenv("TOPIC_PAYMENTS"), Consumed.with(Serdes.String(), JSON_TEXT))
            .to(System.getenv("TOPIC_ACCEPTED_PAYMENTS"), Produced.with(Serdes.String(), JSON_TEXT));

        KafkaStreams app = new KafkaStreams(builder.build(), p);
        app.setStateListener((now, before) -> System.out.println("state " + before + " -> " + now));
        app.setUncaughtExceptionHandler(e -> {
            System.out.println("stream thread died: " + e);
            return StreamThreadExceptionResponse.SHUTDOWN_CLIENT;
        });
        app.start();
        Thread.sleep(15_000);
        System.out.println("state at the end: " + app.state());
        app.close(Duration.ofSeconds(10));
    }
}

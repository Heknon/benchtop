// The lab's record-cache trial (kafka-streams/record-cache): counts records per key from
// one topic into another with a given statestore.cache.max.bytes, for a fixed time.
// Run: java -cp "$KAFKA_HOME/libs/*" RecordCacheTrial.java <in> <out> <application.id> <cache bytes> <seconds> <state dir>
import java.time.Duration;
import java.util.Properties;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.Grouped;
import org.apache.kafka.streams.kstream.Produced;

public class RecordCacheTrial {
    public static void main(String[] a) throws Exception {
        Properties p = new Properties();
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, a[2]);
        p.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, System.getenv("KAFKA_BOOTSTRAP"));
        p.put("security.protocol", "SASL_PLAINTEXT");
        p.put("sasl.mechanism", "SCRAM-SHA-512");
        p.put("sasl.jaas.config", "org.apache.kafka.common.security.scram.ScramLoginModule required username=\""
            + System.getenv("KAFKA_USERNAME") + "\" password=\"" + System.getenv("KAFKA_PASSWORD") + "\";");
        p.put(StreamsConfig.STATE_DIR_CONFIG, a[5]);
        p.put(StreamsConfig.STATESTORE_CACHE_MAX_BYTES_CONFIG, Long.parseLong(a[3]));
        // commit.interval.ms stays at its at_least_once default (30 s)

        StreamsBuilder b = new StreamsBuilder();
        b.stream(a[0], Consumed.with(Serdes.String(), Serdes.String()))
            .groupByKey(Grouped.with(Serdes.String(), Serdes.String()))
            .count()
            .toStream()
            .mapValues(n -> Long.toString(n))
            .to(a[1], Produced.with(Serdes.String(), Serdes.String()));
        KafkaStreams app = new KafkaStreams(b.build(), p);
        app.setStateListener((now, before) -> System.out.println("record-cache " + before + " -> " + now));
        app.start();
        Thread.sleep(Long.parseLong(a[4]) * 1000);
        app.close(Duration.ofSeconds(15));
        System.out.println("record-cache closed");
    }
}

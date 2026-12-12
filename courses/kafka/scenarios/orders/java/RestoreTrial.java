// The lab's restoring-state trial (kafka-streams/restoring-state): instance A of a Streams
// app counts every record into a store. With <standbys> = 1, instance B runs next to it and
// keeps a standby copy. A then leaves the group (closed, as if its pod were lost); with 0
// standbys, B starts at that moment as the replacement, with an empty state directory.
// The program measures how long B takes to write its first output. (With B running and
// num.standby.replicas = 0, Kafka 4.3 still gave B a warm-up copy of the store, so the
// no-standby case starts B only at the failover.)
// Run: java -cp "$KAFKA_HOME/libs/*" RestoreTrial.java <in> <out> <application.id> <standbys> <state dir> <records>
// Prints: "restored <n> records in <ms> ms" (B's restorations) and "first output after failover: <ms> ms".
import java.io.File;
import java.time.Duration;
import java.util.Collection;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.atomic.AtomicLong;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.CloseOptions;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.LagInfo;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.Grouped;
import org.apache.kafka.streams.kstream.Materialized;
import org.apache.kafka.streams.kstream.Produced;
import org.apache.kafka.streams.processor.StateRestoreListener;

public class RestoreTrial {
    static final AtomicLong processedA = new AtomicLong();
    static final AtomicLong firstOutputB = new AtomicLong();

    static Properties props(String[] a, String instance) {
        Properties p = new Properties();
        p.put(StreamsConfig.APPLICATION_ID_CONFIG, a[2]);
        p.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, System.getenv("KAFKA_BOOTSTRAP"));
        p.put("security.protocol", "SASL_PLAINTEXT");
        p.put("sasl.mechanism", "SCRAM-SHA-512");
        p.put("sasl.jaas.config", "org.apache.kafka.common.security.scram.ScramLoginModule required username=\""
            + System.getenv("KAFKA_USERNAME") + "\" password=\"" + System.getenv("KAFKA_PASSWORD") + "\";");
        p.put(StreamsConfig.STATE_DIR_CONFIG, new File(a[4], instance).getAbsolutePath());
        p.put(StreamsConfig.NUM_STANDBY_REPLICAS_CONFIG, Integer.parseInt(a[3]));
        p.put(StreamsConfig.COMMIT_INTERVAL_MS_CONFIG, 1000);
        p.put(StreamsConfig.CLIENT_ID_CONFIG, a[2] + "-" + instance);
        // Small restore fetches, so the trial's byte-rate quota on the restore consumer
        // spreads restoration over time instead of throttling after one 50 MB fetch.
        p.put(StreamsConfig.restoreConsumerPrefix("max.partition.fetch.bytes"), 262144);
        p.put(StreamsConfig.restoreConsumerPrefix("fetch.max.bytes"), 262144);
        return p;
    }

    static KafkaStreams instance(String[] a, String name) {
        StreamsBuilder b = new StreamsBuilder();
        b.stream(a[0], Consumed.with(Serdes.String(), Serdes.String()))
            .peek((k, v) -> { if (name.equals("a")) processedA.incrementAndGet(); })
            .groupByKey(Grouped.with(Serdes.String(), Serdes.String()))
            .count(Materialized.as("counts"))
            .toStream()
            .peek((k, v) -> { if (name.equals("b") && k.startsWith("probe")) firstOutputB.compareAndSet(0, System.currentTimeMillis()); })
            .mapValues(n -> Long.toString(n))
            .to(a[1], Produced.with(Serdes.String(), Serdes.String()));
        KafkaStreams s = new KafkaStreams(b.build(), props(a, name));
        s.setStateListener((now, before) -> System.out.println("instance " + name + ": " + before + " -> " + now));
        return s;
    }

    static boolean waitFor(java.util.function.BooleanSupplier ok, long ms) throws InterruptedException {
        long end = System.currentTimeMillis() + ms;
        while (System.currentTimeMillis() < end) {
            if (ok.getAsBoolean()) return true;
            Thread.sleep(200);
        }
        return false;
    }

    static long standbyLag(KafkaStreams s) {
        long lag = -1;
        for (Map<Integer, LagInfo> parts : s.allLocalStorePartitionLags().values())
            for (LagInfo l : parts.values()) lag = Math.max(lag, l.offsetLag());
        return lag;
    }

    static String describe(KafkaStreams s) {
        StringBuilder sb = new StringBuilder();
        for (var t : s.metadataForLocalThreads()) sb.append("active=").append(t.activeTasks().size()).append(" standby=").append(t.standbyTasks().size()).append(" ");
        for (var e : s.allLocalStorePartitionLags().entrySet())
            for (var l : e.getValue().values()) sb.append(e.getKey()).append(" position=").append(l.currentOffsetPosition()).append(" end=").append(l.endOffsetPosition()).append(" ");
        return sb.toString();
    }

    public static void main(String[] a) throws Exception {
        long records = Long.parseLong(a[5]);
        int standbys = Integer.parseInt(a[3]);

        KafkaStreams A = instance(a, "a");
        A.start();
        if (!waitFor(() -> processedA.get() >= records, 180_000)) System.out.println("instance a processed only " + processedA.get());
        System.out.println("instance a processed " + processedA.get() + " records");
        Thread.sleep(3000); // a commit (and the changelog flush) after the last record
        System.out.println("instance a: changelog " + describe(A));

        KafkaStreams B = instance(a, "b");
        final long[] restoreStart = {0};
        B.setGlobalStateRestoreListener(new StateRestoreListener() {
            public void onRestoreStart(TopicPartition tp, String store, long start, long end) {
                restoreStart[0] = System.currentTimeMillis();
                System.out.println("instance b: restore of " + store + " starts, " + (end - start) + " records to read");
            }
            public void onBatchRestored(TopicPartition tp, String store, long end, long n) { }
            public void onRestoreEnd(TopicPartition tp, String store, long total) {
                System.out.println("restored " + total + " records in " + (System.currentTimeMillis() - restoreStart[0]) + " ms");
            }
        });
        if (standbys > 0) {
            // B runs next to A and keeps a standby copy of the store.
            B.start();
            waitFor(() -> B.state() == KafkaStreams.State.RUNNING, 60_000);
            boolean caught = waitFor(() -> standbyLag(B) == 0, 120_000);
            System.out.println("instance b: standby " + (caught ? "caught up" : "still lagging " + standbyLag(B)));
            Thread.sleep(3000);
            System.out.println("instance b before the failover: " + describe(B));
        }

        Properties pp = props(a, "probe");
        pp.put("key.serializer", StringSerializer.class.getName());
        pp.put("value.serializer", StringSerializer.class.getName());
        try (KafkaProducer<String, String> probe = new KafkaProducer<>(pp)) {
            long t0 = System.currentTimeMillis();
            System.out.println("failover: instance a leaves the group");
            A.close(CloseOptions.groupMembershipOperation(CloseOptions.GroupMembershipOperation.LEAVE_GROUP).withTimeout(Duration.ofSeconds(10)));
            // Without a standby, B is the replacement instance: it starts now, with an empty state directory.
            if (standbys == 0) B.start();
            int n = 0;
            while (firstOutputB.get() == 0 && System.currentTimeMillis() - t0 < 150_000) {
                probe.send(new ProducerRecord<>(a[0], "probe-" + (n++), "probe"));
                probe.flush();
                Thread.sleep(100);
            }
            long first = firstOutputB.get();
            System.out.println(first == 0 ? "first output after failover: none" : "first output after failover: " + (first - t0) + " ms");
        }
        B.close(Duration.ofSeconds(10));
        System.out.println("restoring-state done");
    }
}

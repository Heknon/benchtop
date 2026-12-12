// partner-api: relays partner orders' "created" updates to order-updates, with the Java
// client's default partitioner (murmur2 of the key). It reads `orders` as group
// "partner-api" and picks the records whose `source` header is "partner".
// Run: java -cp "$KAFKA_HOME/libs/*" PartnerApi.java
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Properties;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.header.Header;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;

public class PartnerApi {
    public static void main(String[] args) {
        Properties c = new Properties();
        c.put("bootstrap.servers", System.getenv("KAFKA_BOOTSTRAP"));
        c.put("security.protocol", "SASL_PLAINTEXT");
        c.put("sasl.mechanism", "SCRAM-SHA-512");
        c.put("sasl.jaas.config", "org.apache.kafka.common.security.scram.ScramLoginModule required username=\""
            + System.getenv("KAFKA_USERNAME") + "\" password=\"" + System.getenv("KAFKA_PASSWORD") + "\";");
        Properties p = (Properties) c.clone();
        c.put("group.id", "partner-api");
        c.put("auto.offset.reset", "latest");
        c.put("key.deserializer", StringDeserializer.class.getName());
        c.put("value.deserializer", ByteArrayDeserializer.class.getName());
        p.put("key.serializer", StringSerializer.class.getName());
        p.put("value.serializer", StringSerializer.class.getName());
        p.put("linger.ms", 5);
        try (KafkaConsumer<String, byte[]> consumer = new KafkaConsumer<>(c); KafkaProducer<String, String> producer = new KafkaProducer<>(p)) {
            consumer.subscribe(List.of("orders"));
            System.out.println("partner-api relaying partner orders");
            while (true) {
                for (ConsumerRecord<String, byte[]> r : consumer.poll(Duration.ofMillis(500))) {
                    Header h = r.headers().lastHeader("source");
                    if (h == null || !"partner".equals(new String(h.value(), StandardCharsets.UTF_8))) continue;
                    String v = "{\"order_id\":\"" + r.key() + "\",\"status\":\"created\",\"source\":\"partner\"}";
                    producer.send(new ProducerRecord<>("order-updates", r.key(), v));
                }
                consumer.commitAsync();
            }
        }
    }
}

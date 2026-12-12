import java.io.FileInputStream;
import java.util.Properties;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.serialization.StringSerializer;

public class App {
    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new FileInputStream("client.properties"));
        p.put("key.serializer", StringSerializer.class.getName());
        p.put("value.serializer", StringSerializer.class.getName());
        try (var producer = new KafkaProducer<String, String>(p)) {
            for (int i = 0; i < 10; i++) producer.send(new ProducerRecord<>(System.getenv("TOPIC_EVENTS"), "k" + i, "v" + i)).get();
        }
        System.out.println("sent 10");
    }
}

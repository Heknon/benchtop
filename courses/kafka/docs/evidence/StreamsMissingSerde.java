import org.apache.kafka.common.serialization.*;
import org.apache.kafka.streams.*;
import org.apache.kafka.streams.kstream.*;
import java.util.*;
public class StreamsMissingSerde {
  public static void main(String[] a) {
    StreamsBuilder b = new StreamsBuilder();
    b.stream("in", Consumed.with(Serdes.String(), Serdes.String()))
     .flatMapValues(v -> Arrays.asList(v.toLowerCase().split(" ")))
     .groupBy((k, w) -> w).count().toStream()
     .to("out", Produced.with(Serdes.String(), Serdes.Long()));
    Properties p = new Properties();
    p.put(StreamsConfig.APPLICATION_ID_CONFIG, "wc"); p.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "dummy:1234");
    try (TopologyTestDriver d = new TopologyTestDriver(b.build(), p)) {
      var in = d.createInputTopic("in", new StringSerializer(), new StringSerializer());
      var out = d.createOutputTopic("out", new StringDeserializer(), new LongDeserializer());
      in.pipeInput("k", "kafka streams kafka");
      System.out.println(out.readKeyValuesToMap());
    }
  }
}

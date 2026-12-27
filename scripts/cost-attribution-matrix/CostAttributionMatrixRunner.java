import io.gavio.exporters.JsonlRuntimeExporter;
import io.gavio.inspector.CostAttributionReport;
import io.gavio.inspector.InspectorEvent;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public final class CostAttributionMatrixRunner {

    private CostAttributionMatrixRunner() {}

    public static void main(String[] args) {
        try {
            switch (args[0]) {
                case "produce" -> produce(Path.of(args[1]), Path.of(args[2]));
                case "consume" -> consume(Path.of(args[1]), args[2]);
                case "reject" -> reject(Path.of(args[1]), args[2]);
                default -> throw new IllegalArgumentException("mode must be produce, consume, or reject");
            }
        } catch (Exception error) {
            System.err.println("cost attribution runner failed: " + error.getMessage());
            System.exit(2);
        }
    }

    private static void produce(Path input, Path output) throws Exception {
        Object parsed = Json.parse(Files.readString(input));
        if (!(parsed instanceof List<?> events)) throw new IllegalArgumentException("event input must be an array");
        JsonlRuntimeExporter exporter = new JsonlRuntimeExporter(output);
        for (Object rawEvent : events) {
            Map<String, Object> event = asMap(rawEvent);
            Map<String, Object> data = asMap(event.get("data"));
            exporter.exportEvent(new InspectorEvent(
                    String.valueOf(event.get("eventId")),
                    String.valueOf(event.get("traceId")),
                    String.valueOf(event.get("type")),
                    ((Number) event.get("tNs")).longValue(),
                    ((Number) event.get("seq")).intValue(),
                    data));
        }
    }

    private static void consume(Path input, String groupBy) throws Exception {
        Map<String, Object> report = CostAttributionReport.build(readJsonl(input), groupBy);
        System.out.println(Json.write(report));
    }

    private static void reject(Path input, String groupBy) throws Exception {
        CostAttributionReport.build(readJsonl(input), groupBy);
        throw new IllegalStateException("unsupported groupBy was accepted");
    }

    private static List<Map<String, Object>> readJsonl(Path path) throws Exception {
        List<Map<String, Object>> events = new ArrayList<>();
        for (String line : Files.readAllLines(path)) {
            if (!line.isBlank()) events.add(Json.parseObject(line));
        }
        return events;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object value) {
        if (!(value instanceof Map<?, ?>)) throw new IllegalArgumentException("event value must be an object");
        return (Map<String, Object>) value;
    }
}

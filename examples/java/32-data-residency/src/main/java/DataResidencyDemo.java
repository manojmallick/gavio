import io.gavio.Gateway;
import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.GavioRequest;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.providers.MockProvider;
import io.gavio.providers.RegionAwareAdapter;
import io.gavio.types.EndpointRegion;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** Request-level residency enforcement and metadata-only audit evidence. */
public final class DataResidencyDemo {
    public static void main(String[] args) {
        List<AuditRecord> records = new ArrayList<>();
        var sink = (io.gavio.interceptors.audit.AuditSink) record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };

        var euAdapter = RegionAwareAdapter.withEndpointRegions(
                new MockProvider("processed in EU"), List.of(new EndpointRegion("eu-west-1", "eu")));
        var usAdapter = RegionAwareAdapter.withEndpointRegions(
                new MockProvider("must not be returned"), List.of(new EndpointRegion("us-east-1", "us")));
        Gateway euGateway = Gateway.builder().adapter(euAdapter).use(new AuditInterceptor(sink)).build();
        Gateway usGateway = Gateway.builder().adapter(usAdapter).use(new AuditInterceptor(sink)).build();
        GavioRequest request = GavioRequest.builder()
                .message("user", "process this request")
                .residency("eu")
                .build();

        var response = euGateway.complete(request).join();
        System.out.println("EU request: " + response.content());
        System.out.println("EU audit decision: " + records.get(0).dataResidency().get(0));

        try {
            usGateway.complete(request).join();
        } catch (CompletionException error) {
            if (!(error.getCause() instanceof ResidencyPolicyBlockedException blocked)) {
                throw error;
            }
            AuditRecord record = records.get(1);
            System.out.println("US request blocked before provider call: " + blocked.reason());
            System.out.println("Blocked audit status: " + record.status());
            System.out.println("Blocked audit decision: " + record.dataResidency().get(0));
        }
    }
}

// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import org.eclipse.edc.connector.dataplane.selector.spi.DataPlaneSelectorService;
import org.eclipse.edc.connector.dataplane.selector.spi.instance.DataPlaneInstance;
import org.eclipse.edc.connector.dataplane.spi.edr.EndpointDataReferenceServiceRegistry;
import org.eclipse.edc.connector.dataplane.spi.pipeline.PipelineService;
import org.eclipse.edc.runtime.metamodel.annotation.Extension;
import org.eclipse.edc.runtime.metamodel.annotation.Inject;
import org.eclipse.edc.spi.EdcException;
import org.eclipse.edc.spi.system.ServiceExtension;
import org.eclipse.edc.spi.system.ServiceExtensionContext;
import org.eclipse.edc.web.spi.configuration.context.ControlApiUrl;

@Extension(PullRegistration.NAME)
public class PullRegistration implements ServiceExtension {
    public static final String NAME = "Lab HttpData-PULL Registration";
    private static final String SOURCE = "HttpData";
    private static final String TRANSFER_TYPE = SOURCE + "-PULL";

    @Inject private DataPlaneSelectorService selector;
    @Inject private ControlApiUrl controlApiUrl;
    @Inject private PipelineService pipelineService;
    @Inject private EndpointDataReferenceServiceRegistry edrRegistry;

    private ServiceExtensionContext context;

    @Override public String name() { return NAME; }

    @Override public void initialize(ServiceExtensionContext context) { this.context = context; }

    @Override
    public void start() {
        var monitor = context.getMonitor().withPrefix("PullRegistration");
        if (!pipelineService.supportedSourceTypes().contains(SOURCE)
                || !edrRegistry.supportedDestinationTypes().contains(SOURCE)) {
            throw new EdcException("Embedded data plane lacks HttpData source/EDR support; not registering");
        }
        var instance = DataPlaneInstance.Builder.newInstance()
                .id(context.getComponentId())
                .url(controlApiUrl.get().toString() + "/v1/dataflows")
                .allowedSourceType(SOURCE)
                .allowedTransferType(TRANSFER_TYPE)
                .build();
        selector.register(instance)
                .onSuccess(v -> monitor.debug("Registered " + TRANSFER_TYPE))
                .orElseThrow(f -> new EdcException("Registration failed: " + f.getFailureDetail()));
    }
}

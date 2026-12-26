# Private Studio monitoring

Use this profile for an unattended collector at one site with two ready
[managed Studio replicas](managed-studio.md). The collector has no editor
access. The site owns the monitoring service, its credentials, the contact
rota and any paging destination. The example sends no notifications.

## Bind the collector to one identity

1. Configure the [browser and API](managed-studio.md#set-up-the-identity-service)
   first. Use a separate confidential client such as `studio-prometheus`
   for the [Keycloak service account](https://www.keycloak.org/docs/latest/server_admin/index.html#_service_accounts).
   Enable client authentication and service accounts. Disable browser,
   implicit and password flows, broad default scopes and refresh tokens.
2. Restrict its role scope and service account assignments to the `monitor`
   role on the Studio API. Include the same explicit API audience as the
   browser. Keep the token lifetime short, for example five minutes.
   Obtain the service account's exact user ID from the realm administrator.
   The client ID and this subject are separate identifiers.
3. Put the client credential in the site's secret store. Mount it as a
   read-only file in the collector. Keep it out of Studio, Git, environment
   dumps, URLs, command lines and rendered manifests. Protect the collector's
   API and network. Do not expose `/ops/` through a public gateway.
4. Add all three options to the [render command](managed-studio.md#install-on-an-approved-cluster).

```sh
--monitor-client-id studio-prometheus \
--monitor-subject "$SERVICE_ACCOUNT_ID" \
--monitor-namespace observability
```

With these options, browser tokens no longer grant access to `/ops/metrics`.
The collector must have exactly the one API role, with the expected client
and subject. Extra API roles block the scrape. Its token cannot open a
session, inspect files or make deliveries. It follows the same issuer, API
audience, signing key, lifetime and [recovery checkpoint](managed-studio.md#reopen-after-identity-recovery)
checks as a browser. Without the three options the original browser client
with a monitor role remains available for supervised tests.

## Collect one series per worker

The renderer adds a [headless Service](https://kubernetes.io/docs/concepts/services-networking/service/#headless-services)
named `studio-monitor`. DNS returns individual ready endpoints. Alternating
between workers behind a load balancer would mix their counters.

* Restrict the `studio-access=monitor` label in the selected namespace to the
  approved collector pods. The additional network policy peer must match
  **both** the namespace and pod label. It allows TCP 8443 to the application.
  The API enforces the route and role boundaries. Confirm that the site's
  networking implementation enforces the policy. Restrict collector egress
  to the required DNS, token service, scrape targets and operational systems.
* Start with `deploy/studio/monitoring/prometheus.yml` and `rules.yml`.
  Configure the actual Studio namespace and cluster DNS suffix, realm URL,
  certificate name, trusted issuers and credential mount. The example uses
  IPv4 DNS. Select one address family for each deployment to avoid counting
  dual-stack replicas twice. Use an isolated job and rule group per site.
  Do not aggregate unrelated sites into this job.
* The example [Prometheus configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)
  expects the rules and two CA files under `/etc/studio` and the single
  credential at `/run/studio/collector-secret`. Validate both TLS chains
  and names. Rotate the secret with the operator and prove fresh scrapes
  after the previous token expires. Restrict all monitoring data to approved
  readers. Review retention, deletion and recovery with the site.
* Check the configuration with `promtool check config` in the same mount
  layout. Require two different instances, each with a fresh `up` of 1 and
  an application counter. Check the real exporter in a staging environment.
  Keep a separate liveness check on the collector and the notification path.
  An unavailable Prometheus process cannot page about itself.

## Respond to alerts

The example evaluates every 15 seconds. The five-minute increases are
estimates from sampled counters. Keep operation-level evidence separately
for agreement and acceptance. The error budget is a proposed starting
point. Have the site approve changes to windows, thresholds and routing.

| Alert | Condition | First action |
|---|---|---|
| StudioMonitoringLost | No successful worker with Studio counters for 30 s | Check discovery, issuer, credential, trust chain and worker readiness from a separate approved vantage point. Determine whether users are affected. |
| StudioMonitoringDegraded | Only one worker reporting for one minute | Check rolling changes, pod readiness, DNS and connection policy. Restore the second worker before another change. |
| StudioServiceErrors | At least 0.5% of eligible operations return 429 or 5xx for two minutes | Separate capacity and service failures. Check concurrency, restarts and the issuer. Suspend a failing rollout. |
| StudioSlowReviews | More than 5% of completed 200 reviews exceed two seconds on the worker for two minutes | Compare payload sizes, resource limits and the user's end-to-end timings. |
| StudioAccessRefusals | At least ten 401 or 403 responses in five minutes, sustained for one minute | Check recent role, token and clock changes. Preserve restricted request IDs and refer suspicious events to the site owner. |

Only routes in the Studio operation policy count. Eligible operations are
2xx responses plus 429 and 5xx. Intentional validation and permission
refusals, disconnected requests, static assets, probes, sessions and scrapes
do not dilute the denominator. The worker histogram excludes the browser
and much of the network. A clean dashboard cannot establish delivery
integrity, client latency, scheduled uptime or recovery objectives.
Use the [service trial](managed-studio.md#measure-the-proposed-two-replica-workload)
and [request recovery](managed-studio.md#recover-restricted-request-records)
as separate checks.

## Rehearse locally

Use the [isolated prerequisites](managed-studio.md#repeat-the-local-rehearsal)
and a reviewed local image. Install no credentials on the host. The fixture
uses the pinned images from the lab modules and a temporary private realm.

```sh
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from database_lab import POSTGRES; print(POSTGRES)')"
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from monitoring import PROMETHEUS; print(PROMETHEUS)')"
python deploy/studio/qa/monitoring.py --image "$IMAGE" --output "$work/monitoring.json"
```

The test runs [rule checks](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)
in a network-isolated container, then discovers two workers via private
Docker DNS. It checks access boundaries, triggers refusal and replica alerts,
observes an expired token refusal and replaces the missing worker. The
refusal alert should still be active when the replica alert clears. This
test uses the actual scrape and evaluation intervals. Allow several minutes.
The report contains aggregate observations only. A site must still test
cluster DNS, policy enforcement, paging, acknowledgement and escalation.

### Verify discovery after a Kubernetes pod replacement

With the same images and [local cluster prerequisites](managed-studio.md#test-a-local-cluster-and-recover-the-service),
run the following separate exercise. It creates its own temporary kind
cluster and does not use a site context. Import the exact AMD64 or ARM64
manifest matching the local application image. The cluster loader needs
the individual platform image even when Docker already has its parent
index.

```sh
docker pull "$(PYTHONPATH=deploy/studio/qa python -c \
  'import sys; from cluster_monitoring import collector_image; print(collector_image(sys.argv[1]))' "$IMAGE")"
python deploy/studio/qa/cluster_monitoring.py --image "$IMAGE" --output "$work/cluster-monitoring.json"
```

The collector runs as a non-root process in a restricted pod. Only its
container mounts the credential. The query interface listens on the pod's
loopback device. A separate container in the same pod compares the DNS and
active scrape addresses with the ready worker list. An unlabelled pod and
a labelled pod in a different namespace must both fail to connect. One
worker is then deleted. Require both the DNS answers and authenticated
scrapes to follow the new worker address. Use this evidence only for the
network provider and build tested.

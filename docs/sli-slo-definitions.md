# SLI/SLO Definitions

## Service Level Indicators (SLIs)

### 1. Availability
**Definition**: Percentage of successful requests over total requests

**Formula**:
```
availability = (successful_requests / total_requests) × 100
```

**Measurement**:
- Successful: HTTP status codes 200-499 (excluding 408, 429)
- Failed: HTTP status codes 500-599, timeouts, connection failures

**Prometheus Query**:
```promql
sum(rate(http_requests_total{status!~"5.."}[5m]))
/
sum(rate(http_requests_total[5m]))
```

### 2. Latency
**Definition**: Time taken to process a request

**Metrics**:
- P50 (median): 50% of requests complete within this time
- P95: 95% of requests complete within this time
- P99: 99% of requests complete within this time

**Prometheus Query (P95)**:
```promql
histogram_quantile(0.95,
  sum(rate(http_request_duration_seconds_bucket[5m])) by (le)
)
```

### 3. Error Rate
**Definition**: Percentage of failed requests

**Formula**:
```
error_rate = (failed_requests / total_requests) × 100
```

**Prometheus Query**:
```promql
sum(rate(http_requests_total{status=~"5.."}[5m]))
/
sum(rate(http_requests_total[5m]))
```

### 4. Saturation
**Definition**: Resource utilization (CPU, memory, network, disk)

**Metrics**:
- CPU utilization percentage
- Memory utilization percentage
- Network bandwidth usage
- Disk I/O

**Prometheus Query (CPU)**:
```promql
100 * sum(rate(container_cpu_usage_seconds_total[5m])) by (pod)
/
sum(container_spec_cpu_quota/container_spec_cpu_period) by (pod)
```

## Service Level Objectives (SLOs)

### Production SLOs

| Metric | Target | Measurement Window | Error Budget |
|--------|--------|-------------------|--------------|
| **Availability** | 99.9% | 30 days | 43.2 min/month |
| **Latency (P95)** | < 500ms | 30 days | N/A |
| **Latency (P99)** | < 1s | 30 days | N/A |
| **Error Rate** | < 0.1% | 30 days | 0.1% of requests |

### Development SLOs

| Metric | Target | Measurement Window |
|--------|--------|-------------------|
| **Availability** | 99.0% | 7 days |
| **Latency (P95)** | < 1s | 7 days |
| **Latency (P99)** | < 2s | 7 days |
| **Error Rate** | < 1% | 7 days |

## Error Budget

### What is an Error Budget?

Error budget = 1 - SLO

For 99.9% availability SLO:
- Error budget = 0.1%
- Allowed downtime per month = 43.2 minutes
- Allowed failed requests = 0.1% of total

### Error Budget Policies

**When error budget is healthy (> 50%)**:
- Normal deployment cadence
- Can take calculated risks
- Focus on feature development

**When error budget is low (10-50%)**:
- Increase monitoring
- Reduce deployment frequency
- More thorough testing

**When error budget is depleted (< 10%)**:
- **Deployment freeze** for new features
- Focus only on reliability improvements
- Investigate root causes
- Update runbooks

### Error Budget Burn Rate

**Fast burn (< 2% budget remaining within 1 hour)**:
- **Critical Alert**: Page on-call immediately
- Indicates serious ongoing incident
- Example: Latency spike affecting all users

**Moderate burn (< 5% budget remaining within 6 hours)**:
- **High Priority Alert**: Notify team
- Investigate within business hours
- Example: Slow degradation

**Slow burn (budget depleting over days)**:
- **Warning**: Track and investigate
- May indicate systemic issue
- Example: Gradual increase in errors

### Prometheus Queries for Error Budget

**Calculate Error Budget Remaining**:
```promql
1 - (
  (1 - 0.999) - 
  (1 - sli:availability:ratio)
) / (1 - 0.999)
```

**Calculate Burn Rate (1 hour)**:
```promql
(1 - sli:availability:ratio) / (1 - 0.999)
```

## Alerting Strategy

### Alert Severity Levels

**Critical (Page immediately)**:
- SLO violation in progress
- Error budget depleting rapidly
- Service completely down

**High (Notify within 15 minutes)**:
- Approaching SLO violation
- Error budget < 25%
- Significant degradation

**Warning (Notify within 1 hour)**:
- Minor SLO degradation
- Error budget < 50%
- Non-critical issues

**Info (Log only)**:
- Everything else
- Informational metrics

### Multi-Window, Multi-Burn-Rate Alerts

**1-Hour Window, High Burn Rate**:
```yaml
- alert: ErrorBudgetBurn1h
  expr: |
    (1 - sli:availability:ratio{job="app"}) / (1 - 0.999) > 14.4
  for: 2m
  labels:
    severity: critical
    window: 1h
  annotations:
    summary: "High error budget burn rate (1h window)"
```

**6-Hour Window, Moderate Burn Rate**:
```yaml
- alert: ErrorBudgetBurn6h
  expr: |
    (1 - sli:availability:ratio{job="app"}) / (1 - 0.999) > 6
  for: 15m
  labels:
    severity: high
    window: 6h
```

**3-Day Window, Slow Burn Rate**:
```yaml
- alert: ErrorBudgetBurn3d
  expr: |
    (1 - sli:availability:ratio{job="app"}) / (1 - 0.999) > 1
  for: 1h
  labels:
    severity: warning
    window: 3d
```

## SLO Review Process

### Weekly Review
- Check error budget consumption
- Review recent incidents
- Identify trends
- Update alerts if needed

### Monthly Review
- Evaluate if SLOs are appropriate
- Assess error budget policies
- Review alert fatigue metrics
- Update documentation

### Quarterly Review
- Revisit SLO targets
- Analyze long-term trends
- Update error budget policies
- Present to stakeholders

## Tools and Dashboards

### Grafana Dashboards
1. **SLO Overview Dashboard**
   - Current SLO compliance
   - Error budget status
   - Historical trends

2. **Error Budget Dashboard**
   - Burn rate graphs
   - Budget consumption timeline
   - Projected depletion date

3. **Incident Timeline**
   - Past SLO violations
   - MTTR tracking
   - Incident frequency

### Prometheus Recording Rules
```yaml
- record: slo:availability:30d
  expr: |
    sum(rate(http_requests_total{status!~"5.."}[30d]))
    /
    sum(rate(http_requests_total[30d]))

- record: slo:error_budget:30d
  expr: |
    1 - ((1 - 0.999) - (1 - slo:availability:30d)) / (1 - 0.999)
```

## References

- [Google SRE Book - SLO](https://sre.google/sre-book/service-level-objectives/)
- [The Art of SLOs](https://sre.google/resources/practices-and-processes/art-of-slos/)
- [Prometheus Best Practices](https://prometheus.io/docs/practices/)

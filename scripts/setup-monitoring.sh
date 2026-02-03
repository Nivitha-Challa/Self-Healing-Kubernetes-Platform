#!/bin/bash
# Setup Monitoring Stack for SRE Self-Healing Platform

set -e

echo "======================================"
echo "Setting up Monitoring Stack"
echo "======================================"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Create namespace
echo -e "${YELLOW}Creating monitoring namespace...${NC}"
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

# Install Prometheus using Helm
echo -e "${YELLOW}Installing Prometheus...${NC}"
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

helm upgrade --install prometheus prometheus-community/prometheus \
  --namespace monitoring \
  --set server.persistentVolume.size=20Gi \
  --set alertmanager.persistentVolume.size=5Gi \
  --set server.retention=30d \
  --values - <<EOF
serverFiles:
  alerting_rules.yml:
    groups:
      - name: slo_alerts
        rules:
          - alert: AvailabilitySLOViolation
            expr: (sum(rate(http_requests_total{status!~"5.."}[30d]))/sum(rate(http_requests_total[30d]))) < 0.999
            for: 5m
            labels:
              severity: critical
            annotations:
              summary: "Availability SLO violated"
  recording_rules.yml:
    groups:
      - name: sli_recording
        rules:
          - record: sli:availability:ratio
            expr: sum(rate(http_requests_total{status!~"5.."}[5m]))/sum(rate(http_requests_total[5m]))
EOF

# Install Grafana
echo -e "${YELLOW}Installing Grafana...${NC}"
helm repo add grafana https://grafana.github.io/helm-charts
helm upgrade --install grafana grafana/grafana \
  --namespace monitoring \
  --set persistence.enabled=true \
  --set persistence.size=10Gi \
  --set adminPassword=admin \
  --values - <<EOF
datasources:
  datasources.yaml:
    apiVersion: 1
    datasources:
      - name: Prometheus
        type: prometheus
        url: http://prometheus-server
        access: proxy
        isDefault: true
dashboardProviders:
  dashboardproviders.yaml:
    apiVersion: 1
    providers:
      - name: 'default'
        orgId: 1
        folder: ''
        type: file
        disableDeletion: false
        editable: true
        options:
          path: /var/lib/grafana/dashboards/default
EOF

# Wait for deployments
echo -e "${YELLOW}Waiting for deployments to be ready...${NC}"
kubectl wait --for=condition=available --timeout=300s deployment/prometheus-server -n monitoring
kubectl wait --for=condition=available --timeout=300s deployment/grafana -n monitoring

# Get Grafana admin password
GRAFANA_PASSWORD=$(kubectl get secret --namespace monitoring grafana -o jsonpath="{.data.admin-password}" | base64 --decode)

echo -e "${GREEN}======================================"
echo "Monitoring Stack Installation Complete!"
echo "======================================${NC}"
echo ""
echo "Access Grafana:"
echo "  kubectl port-forward svc/grafana 3000:80 -n monitoring"
echo "  URL: http://localhost:3000"
echo "  Username: admin"
echo "  Password: $GRAFANA_PASSWORD"
echo ""
echo "Access Prometheus:"
echo "  kubectl port-forward svc/prometheus-server 9090:80 -n monitoring"
echo "  URL: http://localhost:9090"
echo ""
echo "Access Alertmanager:"
echo "  kubectl port-forward svc/prometheus-alertmanager 9093:80 -n monitoring"
echo "  URL: http://localhost:9093"

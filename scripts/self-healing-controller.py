#!/usr/bin/env python3
"""
Self-Healing Kubernetes Controller
Monitors cluster health and automatically remediates issues
"""

import time
import logging
from datetime import datetime, timedelta
from kubernetes import client, config, watch
from prometheus_client import start_http_server, Counter, Histogram
import requests
import json

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Prometheus metrics
pod_restarts = Counter('self_healing_pod_restarts_total', 'Total pod restarts initiated')
node_cordons = Counter('self_healing_node_cordons_total', 'Total nodes cordoned')
remediation_duration = Histogram('self_healing_remediation_duration_seconds', 'Time taken for remediation')

class SelfHealingController:
    def __init__(self):
        """Initialize Kubernetes client"""
        try:
            config.load_incluster_config()
        except:
            config.load_kube_config()
        
        self.v1 = client.CoreV1Api()
        self.apps_v1 = client.AppsV1Api()
        self.autoscaling_v1 = client.AutoscalingV1Api()
        
        # Configuration
        self.check_interval = 30  # seconds
        self.pod_restart_threshold = 5
        self.node_unhealthy_threshold = 3
        self.remediation_cooldown = timedelta(minutes=5)
        self.last_remediation = {}
        
    def run(self):
        """Main controller loop"""
        logger.info("Starting Self-Healing Controller...")
        start_http_server(8000)  # Expose Prometheus metrics
        
        while True:
            try:
                self.check_pod_health()
                self.check_node_health()
                self.check_deployment_health()
                self.check_resource_usage()
                time.sleep(self.check_interval)
            except Exception as e:
                logger.error(f"Error in main loop: {e}")
                time.sleep(self.check_interval)
    
    def check_pod_health(self):
        """Monitor and remediate unhealthy pods"""
        logger.debug("Checking pod health...")
        
        try:
            pods = self.v1.list_pod_for_all_namespaces(watch=False)
            
            for pod in pods.items:
                # Skip system namespaces
                if pod.metadata.namespace in ['kube-system', 'kube-public', 'kube-node-lease']:
                    continue
                
                # Check pod status
                if pod.status.phase in ['Failed', 'Unknown']:
                    self.handle_failed_pod(pod)
                
                # Check for excessive restarts
                for container_status in pod.status.container_statuses or []:
                    if container_status.restart_count > self.pod_restart_threshold:
                        self.handle_crashloop_pod(pod, container_status)
                
                # Check for pending pods
                if pod.status.phase == 'Pending':
                    pending_duration = datetime.now() - pod.metadata.creation_timestamp.replace(tzinfo=None)
                    if pending_duration > timedelta(minutes=5):
                        self.handle_pending_pod(pod)
                        
        except Exception as e:
            logger.error(f"Error checking pod health: {e}")
    
    def handle_failed_pod(self, pod):
        """Handle failed pods"""
        pod_key = f"{pod.metadata.namespace}/{pod.metadata.name}"
        
        if self.should_remediate(pod_key):
            logger.warning(f"Pod {pod_key} is in Failed state. Deleting...")
            
            try:
                self.v1.delete_namespaced_pod(
                    name=pod.metadata.name,
                    namespace=pod.metadata.namespace,
                    body=client.V1DeleteOptions()
                )
                pod_restarts.inc()
                self.record_remediation(pod_key)
                logger.info(f"Successfully deleted failed pod {pod_key}")
                
            except Exception as e:
                logger.error(f"Failed to delete pod {pod_key}: {e}")
    
    def handle_crashloop_pod(self, pod, container_status):
        """Handle crash-looping pods"""
        pod_key = f"{pod.metadata.namespace}/{pod.metadata.name}"
        
        logger.warning(
            f"Pod {pod_key} container {container_status.name} "
            f"has restarted {container_status.restart_count} times"
        )
        
        # Check if this is a deployment/replicaset controlled pod
        if pod.metadata.owner_references:
            for owner in pod.metadata.owner_references:
                if owner.kind == 'ReplicaSet':
                    self.check_deployment_rollback(pod.metadata.namespace, owner.name)
    
    def handle_pending_pod(self, pod):
        """Handle pods stuck in pending state"""
        pod_key = f"{pod.metadata.namespace}/{pod.metadata.name}"
        logger.warning(f"Pod {pod_key} has been pending for too long")
        
        # Check for common issues
        if pod.status.conditions:
            for condition in pod.status.conditions:
                if condition.type == 'PodScheduled' and condition.status == 'False':
                    logger.info(f"Pod {pod_key} cannot be scheduled: {condition.message}")
                    # Could trigger node scaling here
    
    def check_node_health(self):
        """Monitor and remediate unhealthy nodes"""
        logger.debug("Checking node health...")
        
        try:
            nodes = self.v1.list_node()
            
            for node in nodes.items:
                node_ready = False
                disk_pressure = False
                memory_pressure = False
                
                for condition in node.status.conditions:
                    if condition.type == 'Ready':
                        node_ready = (condition.status == 'True')
                    if condition.type == 'DiskPressure':
                        disk_pressure = (condition.status == 'True')
                    if condition.type == 'MemoryPressure':
                        memory_pressure = (condition.status == 'True')
                
                # Handle not-ready nodes
                if not node_ready:
                    self.handle_unhealthy_node(node)
                
                # Handle pressure conditions
                if disk_pressure or memory_pressure:
                    self.handle_node_pressure(node, disk_pressure, memory_pressure)
                    
        except Exception as e:
            logger.error(f"Error checking node health: {e}")
    
    def handle_unhealthy_node(self, node):
        """Cordon and drain unhealthy nodes"""
        node_name = node.metadata.name
        
        if self.should_remediate(node_name):
            logger.warning(f"Node {node_name} is not ready. Cordoning...")
            
            try:
                # Cordon the node
                body = {
                    "spec": {
                        "unschedulable": True
                    }
                }
                self.v1.patch_node(node_name, body)
                node_cordons.inc()
                self.record_remediation(node_name)
                logger.info(f"Successfully cordoned node {node_name}")
                
                # Alert operations team
                self.send_alert(
                    severity='critical',
                    title=f'Node {node_name} cordoned',
                    message=f'Node {node_name} is unhealthy and has been cordoned. Manual intervention required.'
                )
                
            except Exception as e:
                logger.error(f"Failed to cordon node {node_name}: {e}")
    
    def handle_node_pressure(self, node, disk_pressure, memory_pressure):
        """Handle nodes under resource pressure"""
        node_name = node.metadata.name
        pressure_types = []
        
        if disk_pressure:
            pressure_types.append('disk')
        if memory_pressure:
            pressure_types.append('memory')
        
        logger.warning(f"Node {node_name} under {', '.join(pressure_types)} pressure")
        
        # Could trigger pod eviction or node scaling here
    
    def check_deployment_health(self):
        """Monitor deployment health"""
        logger.debug("Checking deployment health...")
        
        try:
            deployments = self.apps_v1.list_deployment_for_all_namespaces()
            
            for deployment in deployments.items:
                # Skip system namespaces
                if deployment.metadata.namespace in ['kube-system', 'kube-public']:
                    continue
                
                # Check if deployment is progressing
                if deployment.status.unavailable_replicas:
                    unavailable_ratio = deployment.status.unavailable_replicas / deployment.spec.replicas
                    if unavailable_ratio > 0.5:  # More than 50% unavailable
                        self.handle_unhealthy_deployment(deployment)
                        
        except Exception as e:
            logger.error(f"Error checking deployment health: {e}")
    
    def handle_unhealthy_deployment(self, deployment):
        """Handle unhealthy deployments"""
        deployment_key = f"{deployment.metadata.namespace}/{deployment.metadata.name}"
        logger.warning(f"Deployment {deployment_key} is unhealthy")
        
        # Check recent rollout history
        # Could trigger automatic rollback here
    
    def check_deployment_rollback(self, namespace, replicaset_name):
        """Check if deployment should be rolled back"""
        # Get deployment from replicaset
        try:
            rs = self.apps_v1.read_namespaced_replica_set(replicaset_name, namespace)
            if rs.metadata.owner_references:
                for owner in rs.metadata.owner_references:
                    if owner.kind == 'Deployment':
                        deployment_name = owner.name
                        logger.info(f"Considering rollback for deployment {namespace}/{deployment_name}")
                        # Add rollback logic here
        except Exception as e:
            logger.error(f"Error checking rollback: {e}")
    
    def check_resource_usage(self):
        """Monitor resource usage and trigger scaling"""
        logger.debug("Checking resource usage...")
        # Query Prometheus for resource metrics
        # Could trigger HPA or VPA adjustments
    
    def should_remediate(self, resource_key):
        """Check if enough time has passed since last remediation"""
        if resource_key not in self.last_remediation:
            return True
        
        time_since_last = datetime.now() - self.last_remediation[resource_key]
        return time_since_last > self.remediation_cooldown
    
    def record_remediation(self, resource_key):
        """Record remediation timestamp"""
        self.last_remediation[resource_key] = datetime.now()
    
    def send_alert(self, severity, title, message):
        """Send alert to notification channels"""
        alert = {
            'severity': severity,
            'title': title,
            'message': message,
            'timestamp': datetime.now().isoformat()
        }
        
        logger.info(f"ALERT: {json.dumps(alert)}")
        
        # Send to Slack, PagerDuty, etc.
        # Implementation depends on your alerting setup

if __name__ == '__main__':
    controller = SelfHealingController()
    controller.run()

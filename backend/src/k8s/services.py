import logging
import os
from typing import TYPE_CHECKING

from kubernetes import client, config
from kubernetes.client.models.v1_deployment import V1Deployment
from kubernetes.client.rest import ApiException

from src.k8s import argocd
from src.shared.settings import settings

if TYPE_CHECKING:
    from src.schedules import DeploymentInfo


class DeploymentNotFound(Exception):  # noqa: N818
    """The deployment does not exist (any more)."""


class K8sClient:
    """Kubernetes client wrapper"""

    apps_v1: client.AppsV1Api
    core_v1: client.CoreV1Api
    custom_api: client.CustomObjectsApi
    FLUXCD_ANNOTATION_KEY: str = "kustomize.toolkit.fluxcd.io/reconcile"

    def __init__(self):
        """Initialize Kubernetes client."""
        self.__logger = logging.getLogger(__name__)
        try:
            config.load_incluster_config() if os.getenv("KUBERNETES_SERVICE_HOST") else config.load_kube_config()
        except Exception as e:
            self.__logger.critical(e)
        self.apps_v1 = client.AppsV1Api()
        self.core_v1 = client.CoreV1Api()
        self.custom_api = client.CustomObjectsApi()

    def list_allowed_namespaces(self, label_key: str, label_value: str) -> list[str]:
        """List only namespaces with specific label"""
        try:
            label_selector = f"{label_key}={label_value}"
            namespaces = self.core_v1.list_namespace(label_selector=label_selector, _request_timeout=argocd.REQUEST_TIMEOUT)
            return [ns.metadata.name for ns in namespaces.items]
        except ApiException as e:
            raise Exception(f"Failed to list allowed namespaces: {e}")

    def is_namespace_allowed(self, namespace: str, label_key: str, label_value: str) -> bool:
        """Check if a namespace has the required label"""
        try:
            ns = self.core_v1.read_namespace(namespace, _request_timeout=argocd.REQUEST_TIMEOUT)
            labels = ns.metadata.labels or {}
            return labels.get(label_key) == label_value
        except ApiException:
            return False

    def list_deployments(self, namespace: str) -> list["DeploymentInfo"]:
        """List all deployments in a namespace"""
        from src.schedules import DeploymentInfo
        try:
            deployments = self.apps_v1.list_namespaced_deployment(namespace, _request_timeout=argocd.REQUEST_TIMEOUT)
            result = []
            for deploy in deployments.items:
                info = DeploymentInfo(
                    name=deploy.metadata.name,
                    namespace=deploy.metadata.namespace,
                    replicas=deploy.spec.replicas or 0,
                    available_replicas=deploy.status.available_replicas or 0,
                )
                result.append(info)
            return result
        except ApiException as e:
            raise Exception(f"Failed to list deployments: {e}")

    def get_deployment(self, namespace: str, name: str) -> V1Deployment:
        """Get a specific deployment"""
        try:
            return self.apps_v1.read_namespaced_deployment(name, namespace, _request_timeout=argocd.REQUEST_TIMEOUT)
        except ApiException as e:
            error = DeploymentNotFound if e.status == 404 else Exception
            raise error(f"Failed to get deployment {name} in namespace {namespace}: {e}")

    def get_deployment_replicas(self, namespace: str, name: str) -> int:
        """Get current replica count of a deployment"""
        try:
            deployment = self.get_deployment(namespace, name)
            return deployment.spec.replicas or 0
        except Exception as e:
            raise Exception(f"Failed to get replicas for deployment {name}: {e}")

    def scale_deployment(self, namespace: str, name: str, replicas: int, hibernate: bool = False) -> None:
        """Scale a deployment to specified replicas, pausing GitOps only when hibernating it.

        0 replicas does not imply hibernate: a deployment that was already at 0 is restored to 0.
        """
        scaled = False
        try:
            self._scale_deployment(namespace, name, replicas, hibernate)
            scaled = True
        finally:
            # Release after a scale-up, even a failed one (deleting a schedule does not retry it),
            # and after a failed scale-down
            if settings.ARGOCD_OPTION and (not hibernate or not scaled):
                try:
                    argocd.release(self.custom_api, namespace, name)
                except Exception as e:
                    raise argocd.ResumeError(f"Failed to resume ArgoCD for {namespace}/{name}: {e}") from e

    def _scale_deployment(self, namespace: str, name: str, replicas: int, hibernate: bool) -> None:
        """Set the replicas and the FluxCD annotation in one update"""
        try:
            deployment = self.get_deployment(namespace=namespace, name=name)
            annotations = dict(deployment.metadata.annotations) if deployment.metadata.annotations else {}

            if settings.FLUXCD_OPTION:
                if hibernate:
                    self.__logger.info(f"Scaling down {namespace}/{name}, setting FluxCD annotation to disabled")
                    annotations[self.FLUXCD_ANNOTATION_KEY] = "disabled"
                else:
                    if annotations.get(self.FLUXCD_ANNOTATION_KEY):
                        self.__logger.info(f"Scaling up {namespace}/{name}, removing FluxCD annotation")
                        annotations.pop(self.FLUXCD_ANNOTATION_KEY, None)

            deployment.metadata.annotations = annotations
            deployment.spec.replicas = replicas
            # ArgoCD must stop watching before the replicas go to 0
            if settings.ARGOCD_OPTION and hibernate:
                argocd.pause(self.custom_api, deployment, namespace, name)

            self.apps_v1.replace_namespaced_deployment(
                name=name,
                namespace=namespace,
                body=deployment,
                _request_timeout=argocd.REQUEST_TIMEOUT,
            )
        except DeploymentNotFound:
            raise
        except Exception as e:
            raise Exception(f"Failed to scale deployment {name} to {replicas} replicas: {e}")

    def scale_down(self, namespace: str, name: str) -> None:
        """Scale down deployment to 0 replicas"""
        self.__logger.info(f"Scaling down deployment {namespace}/{name} to 0 replicas")
        self.scale_deployment(namespace=namespace, name=name, replicas=0, hibernate=True)

    def scale_up(self, namespace: str, name: str, replicas: int) -> None:
        """Scale up deployment to specified replicas"""
        self.__logger.info(f"Scaling up deployment {namespace}/{name} to {replicas} replicas")
        self.scale_deployment(namespace=namespace, name=name, replicas=replicas)


# Global instance
k8s_client: K8sClient | None = None


def get_k8s_client() -> K8sClient:
    """Get or create Kubernetes client instance"""
    global k8s_client
    if k8s_client is None:
        k8s_client = K8sClient()
    return k8s_client

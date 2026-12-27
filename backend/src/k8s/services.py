import logging
import os

from kubernetes import client, config
from kubernetes.client.models.v1_deployment import V1Deployment
from kubernetes.client.models.v1_scale import V1Scale
from kubernetes.client.rest import ApiException

from src.k8s import argocd
from src.schedules import DeploymentInfo
from src.shared.settings import settings


class DeploymentNotFoundError(Exception):
    """The deployment (or its namespace) no longer exists."""


class K8sClient:
    """Kubernetes client wrapper"""

    apps_v1: client.AppsV1Api
    core_v1: client.CoreV1Api
    custom_api: client.CustomObjectsApi
    FLUXCD_ANNOTATION_KEY: str = "kustomize.toolkit.fluxcd.io/reconcile"
    PAUSE_MARKER_KEY: str = "h8ber-mate/paused-flux"  # says the pause is ours, not the user's
    REQUEST_TIMEOUT: int = 10  # seconds. Scaling holds a global lock: a hung call must not keep it

    def __init__(self):
        """Initialize Kubernetes client."""
        self.__logger = logging.getLogger(__name__)
        try:
            config.load_incluster_config() if os.getenv("KUBERNETES_SERVICE_HOST") else config.load_kube_config()
        except Exception as e:
            self.__logger.critical(e)
            raise
        self.apps_v1 = client.AppsV1Api()
        self.core_v1 = client.CoreV1Api()
        self.custom_api = client.CustomObjectsApi()

    # def list_namespaces(self) -> list[str]:
    #     """List all namespaces"""
    #     try:
    #         namespaces = self.core_v1.list_namespace()
    #         return [ns.metadata.name for ns in namespaces.items]
    #     except ApiException as e:
    #         raise Exception(f"Failed to list namespaces: {e}")

    def list_allowed_namespaces(self, label_key: str, label_value: str) -> list[str]:
        """List only namespaces with specific label"""
        try:
            label_selector = f"{label_key}={label_value}"
            namespaces = self.core_v1.list_namespace(label_selector=label_selector)
            return [ns.metadata.name for ns in namespaces.items]
        except ApiException as e:
            raise Exception(f"Failed to list allowed namespaces: {e}")

    def is_namespace_allowed(self, namespace: str, label_key: str, label_value: str) -> bool:
        """Check if a namespace has the required label"""
        try:
            ns = self.core_v1.read_namespace(namespace)
            labels = ns.metadata.labels or {}
            return labels.get(label_key) == label_value
        except ApiException:
            return False

    def list_deployments(self, namespace: str) -> list[DeploymentInfo]:
        """List all deployments in a namespace"""
        try:
            deployments = self.apps_v1.list_namespaced_deployment(namespace)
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
            return self.apps_v1.read_namespaced_deployment(name, namespace, _request_timeout=self.REQUEST_TIMEOUT)
        except ApiException as e:
            if e.status == 404:
                raise DeploymentNotFoundError(f"Deployment {namespace}/{name} not found")
            raise Exception(f"Failed to get deployment {name} in namespace {namespace}: {e}")

    def get_deployment_replicas(self, namespace: str, name: str) -> int:
        """Get current replica count of a deployment"""
        return self.get_deployment(namespace, name).spec.replicas or 0

    def scale_deployment(self, namespace: str, name: str, replicas: int) -> None:
        """Scale a deployment, pausing FluxCD/ArgoCD while it is at 0"""
        try:
            # Patch replicas via scale subresource (avoids conflicts with HPA/other controllers)
            scale = V1Scale(
                metadata=client.V1ObjectMeta(name=name, namespace=namespace),
                spec=client.V1ScaleSpec(replicas=replicas),
            )
            try:
                # Pause before scaling down, resume only after scaling up
                if replicas == 0:
                    self._set_flux_pause(namespace, name, paused=True)
                    if settings.ARGOCD_OPTION:
                        argocd.pause(self.custom_api, self.get_deployment(namespace, name), namespace, name)
                self.apps_v1.patch_namespaced_deployment_scale(
                    name=name, namespace=namespace, body=scale, _request_timeout=self.REQUEST_TIMEOUT
                )
            except Exception:
                if replicas == 0:  # still running: do not leave anything paused
                    self._undo_pause(namespace, name)
                raise

            if replicas > 0:
                self._set_flux_pause(namespace, name, paused=False)
                self._release_argocd(namespace, name)
        except Exception as e:
            if isinstance(e, DeploymentNotFoundError) or (isinstance(e, ApiException) and e.status == 404):
                # Nothing left to wake: do not leave its Application paused
                self._release_argocd(namespace, name)
                raise DeploymentNotFoundError(f"Deployment {namespace}/{name} not found")
            raise Exception(f"Failed to scale deployment {name} to {replicas} replicas: {e}")

    def _release_argocd(self, namespace: str, name: str) -> None:
        if settings.ARGOCD_OPTION:
            argocd.release(self.custom_api, namespace, name)

    def _undo_pause(self, namespace: str, name: str) -> None:
        """Best effort after a failed scale-down: the original error is the one to report."""
        for undo in (self._release_argocd, lambda ns, n: self._set_flux_pause(ns, n, paused=False)):
            try:
                undo(namespace, name)
            except Exception as e:
                self.__logger.error(f"Failed to undo the pause of {namespace}/{name}: {e}")

    def _set_flux_pause(self, namespace: str, name: str, paused: bool) -> None:
        """Stop FluxCD from restoring the replicas, or let it again. In a patch, only None removes a key."""
        if not settings.FLUXCD_OPTION:
            return

        current = self.get_deployment(namespace, name).metadata.annotations or {}
        if paused:
            if self.FLUXCD_ANNOTATION_KEY in current:
                return  # already paused or configured by the user: leave it
            patch = {self.FLUXCD_ANNOTATION_KEY: "disabled", self.PAUSE_MARKER_KEY: "true"}
        else:
            if self.PAUSE_MARKER_KEY not in current:
                return
            patch = {self.PAUSE_MARKER_KEY: None}
            if current.get(self.FLUXCD_ANNOTATION_KEY) == "disabled":
                patch[self.FLUXCD_ANNOTATION_KEY] = None

        self.__logger.info(f"{'Pausing' if paused else 'Resuming'} FluxCD on {namespace}/{name}")
        self.apps_v1.patch_namespaced_deployment(
            name=name, namespace=namespace, body={"metadata": {"annotations": patch}}, _request_timeout=self.REQUEST_TIMEOUT
        )

    def scale_down(self, namespace: str, name: str) -> None:
        """Scale down deployment to 0 replicas"""
        self.__logger.info(f"Scaling down deployment {namespace}/{name} to 0 replicas")
        self.scale_deployment(namespace=namespace, name=name, replicas=0)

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

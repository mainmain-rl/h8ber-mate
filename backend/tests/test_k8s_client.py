"""
Tests for the K8sClient class.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.k8s.services import K8sClient


@pytest.fixture
def k8s_client():
    """Create a K8sClient instance for testing."""
    with patch("src.k8s.services.config.load_incluster_config"):
        with patch("src.k8s.services.config.load_kube_config"):
            client = K8sClient()
            return client


def test_k8s_client_initialization(k8s_client):
    """Test that the K8sClient initializes correctly."""
    assert k8s_client.apps_v1 is not None
    assert k8s_client.core_v1 is not None


@pytest.mark.asyncio
async def test_scale_deployment(k8s_client):
    """Test scaling a deployment."""
    # Use MagicMock without strict spec to avoid Kubernetes model validation
    mock_deployment = MagicMock()
    mock_deployment.metadata = MagicMock()
    mock_deployment.metadata.name = "test-deployment"
    mock_deployment.metadata.namespace = "test-namespace"
    mock_deployment.metadata.annotations = {}
    mock_deployment.spec = MagicMock()
    mock_deployment.spec.replicas = 3
    mock_deployment.status = MagicMock()
    mock_deployment.status.replicas = 3
    mock_deployment.status.available_replicas = 3

    # Mock the Kubernetes API client methods
    k8s_client.apps_v1.read_namespaced_deployment = MagicMock(return_value=mock_deployment)
    k8s_client.apps_v1.patch_namespaced_deployment_scale = AsyncMock()
    k8s_client.apps_v1.patch_namespaced_deployment = AsyncMock()

    # Test scaling down
    k8s_client.scale_down("test-namespace", "test-deployment")

    # Verify the deployment scale was patched
    k8s_client.apps_v1.patch_namespaced_deployment_scale.assert_called_once()
    args, kwargs = k8s_client.apps_v1.patch_namespaced_deployment_scale.call_args
    assert kwargs["name"] == "test-deployment"
    assert kwargs["namespace"] == "test-namespace"
    assert kwargs["body"].spec.replicas == 0

    # Reset mocks for next test
    k8s_client.apps_v1.patch_namespaced_deployment_scale.reset_mock()
    k8s_client.apps_v1.patch_namespaced_deployment.reset_mock()

    # Test scaling up
    k8s_client.scale_up("test-namespace", "test-deployment", 5)

    # Verify the deployment scale was patched
    k8s_client.apps_v1.patch_namespaced_deployment_scale.assert_called_once()
    args, kwargs = k8s_client.apps_v1.patch_namespaced_deployment_scale.call_args
    assert kwargs["name"] == "test-deployment"
    assert kwargs["namespace"] == "test-namespace"
    assert kwargs["body"].spec.replicas == 5


def test_get_deployment_replicas(k8s_client):
    """Test getting deployment replicas."""
    mock_deployment = MagicMock()
    mock_deployment.spec.replicas = 3

    # Mock the Kubernetes API client methods
    k8s_client.apps_v1.read_namespaced_deployment = MagicMock(return_value=mock_deployment)

    # Test getting replicas
    replicas = k8s_client.get_deployment_replicas("test-namespace", "test-deployment")

    # Verify the correct method was called
    k8s_client.apps_v1.read_namespaced_deployment.assert_called_once_with(
        "test-deployment", "test-namespace", _request_timeout=10
    )

    # Check that the correct number of replicas was returned
    assert replicas == 3


@pytest.mark.asyncio
async def test_list_deployments(k8s_client):
    """Test listing deployments in a namespace."""
    # Create mock deployment
    mock_deployment = MagicMock()
    mock_deployment.metadata.name = "test-deployment"
    mock_deployment.metadata.namespace = "test-namespace"
    mock_deployment.spec.replicas = 2
    mock_deployment.status.available_replicas = 2

    # Create mock list response
    mock_list = MagicMock()
    mock_list.items = [mock_deployment]

    # Mock the Kubernetes API client methods
    k8s_client.apps_v1.list_namespaced_deployment = MagicMock(return_value=mock_list)

    # Test listing deployments
    deployments = k8s_client.list_deployments("test-namespace")

    # Verify the correct method was called
    k8s_client.apps_v1.list_namespaced_deployment.assert_called_once_with("test-namespace")

    # Check that the deployment was returned
    assert len(deployments) == 1
    assert deployments[0].name == "test-deployment"

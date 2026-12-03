import api from '../api';
import { ENDPOINTS } from './endpoints';

export async function listWebsiteDeployments(businessId) {
  const { data } = await api.get(ENDPOINTS.websiteDeployments(businessId));
  return data;
}

export async function createWebsiteDeployment(businessId, payload) {
  const { data } = await api.post(ENDPOINTS.websiteDeployments(businessId), payload);
  return data;
}

export async function updateWebsiteDeployment(businessId, deploymentId, payload) {
  const { data } = await api.patch(ENDPOINTS.websiteDeployment(businessId, deploymentId), payload);
  return data;
}

export async function updateWebsiteDeploymentStatus(businessId, deploymentId, status) {
  const { data } = await api.patch(
    ENDPOINTS.websiteDeploymentStatus(businessId, deploymentId),
    { status }
  );
  return data;
}

export async function deleteWebsiteDeployment(businessId, deploymentId) {
  await api.delete(ENDPOINTS.websiteDeployment(businessId, deploymentId));
}

export async function getOperations(businessId, category) {
  const { data } = await api.get(ENDPOINTS.websiteOperations(businessId, category));
  return data;
}

export async function saveOperations(businessId, category, settings) {
  const { data } = await api.put(ENDPOINTS.websiteOperations(businessId, category), settings);
  return data;
}

export async function listOperationsActions(businessId, category) {
  const { data } = await api.get(ENDPOINTS.websiteOperations(businessId, category) + '/actions');
  return data;
}

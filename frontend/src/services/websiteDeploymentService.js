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

function doctorScheduleUrl(businessId, doctorId) {
  return ENDPOINTS.websiteOperations(businessId, 'clinic') + '/doctors/' + encodeURIComponent(doctorId) + '/schedule';
}

export async function getDoctorSchedule(businessId, doctorId) {
  const { data } = await api.get(doctorScheduleUrl(businessId, doctorId));
  return data;
}

export async function updateDoctorSlot(businessId, doctorId, payload) {
  await api.patch(doctorScheduleUrl(businessId, doctorId), payload);
}

export async function listOperationsActions(businessId, category) {
  const { data } = await api.get(ENDPOINTS.websiteOperations(businessId, category) + '/actions');
  return data;
}

export async function saveRequest(businessId, category, payload, id) {
  const path = ENDPOINTS.websiteOperations(businessId, category) + '/actions';
  if (id) await api.patch(path + '/' + encodeURIComponent(id), payload);
  else await api.post(path, payload);
}

export async function confirmClinicRequest(businessId, actionId, revision) {
  await api.patch(ENDPOINTS.websiteOperations(businessId, 'clinic') + '/actions/' + encodeURIComponent(actionId) + '/confirm', null, { params: { revision } });
}

export async function deleteOperationsAction(businessId, category, actionId, revision) {
  await api.delete(ENDPOINTS.websiteOperations(businessId, category) + '/actions/' + encodeURIComponent(actionId), { params: { revision } });
}

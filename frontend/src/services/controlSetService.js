import apiClient from '@/api/apiClient';
import { throwApiError } from '@/api/apiError';

export const getControlDocs = async () => {
    try {
        const response = await apiClient.get(`/control-docs`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch control documents. Please try again.');
    }
};

export const uploadControlDoc = async (file) => {
    const formData = new FormData();
    formData.append('original_file', file);
    formData.append('name', file.name);

    try {
        await apiClient.post(`/control-docs`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
    } catch (error) {
        throwApiError(error, 'Failed to upload document. Please try again.');
    }
};

export const updateControlDocDataSubject = async (docId, dataSubject) => {
    try {
        const response = await apiClient.patch(`/control-docs/${docId}`, dataSubject);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to save the data subject. Please try again.');
    }
};

export const deleteControlDoc = async (docId) => {
    try {
        await apiClient.delete(`/control-docs/${docId}`);
    } catch (error) {
        throwApiError(error, 'Failed to delete document. Please try again.');
    }
};

import apiClient from '@/api/apiClient';
import { throwApiError } from '@/api/apiError';

export const getModels = async () => {
    try {
        const response = await apiClient.get(`/models`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch models. Please try again.');
    }
};

/**
 * Makes a model the active one. If the server wants that confirmed first,
 * nothing changes and this returns its comparison of the two models; call
 * again with `confirm` to go ahead. Returns null once the model is active.
 */
export const setActiveModel = async (modelId, { confirm = false } = {}) => {
    try {
        await apiClient.post(`/models/${modelId}/set-active`, confirm ? { confirm } : {});
        return null;
    } catch (error) {
        const comparison = error.response?.status === 409 && error.response.data?.comparison;
        if (comparison) return comparison;
        throwApiError(error, 'Failed to set active model. Please try again.');
    }
};

export const getModelScore = async (modelId) => {
    try {
        const response = await apiClient.get(`/models/${modelId}/score`);
        return response.data;
    } catch (error) {
        throwApiError(error, "Failed to fetch the model's figures. Please try again.");
    }
};

export const scoreModel = async (modelId) => {
    try {
        const response = await apiClient.post(`/models/${modelId}/score`, {});
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to score model. Please try again.');
    }
};

export const scoreAllModels = async () => {
    try {
        const response = await apiClient.post(`/models/score`, {});
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to score models. Please try again.');
    }
};

export const deleteModel = async (modelId) => {
    try {
        await apiClient.delete(`/models/${modelId}`);
    } catch (error) {
        throwApiError(error, 'Failed to delete model. Please try again.');
    }
};

export const getTrainingDocs = async () => {
    try {
        const response = await apiClient.get(`/training-docs`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch training documents. Please try again.');
    }
};

export const getTrainingSchedules = async () => {
    try {
        const response = await apiClient.get(`/schedules`);
        return response.data.length > 0 ? response.data[0] : null;
    } catch (error) {
        throwApiError(error, 'Failed to fetch training schedules. Please try again.');
    }
};

export const createTrainingSchedule = async (scheduleData) => {
    try {
        const response = await apiClient.post(`/schedules`, scheduleData);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to create training schedule. Please try again.');
    }
};

export const deleteTrainingSchedule = async (scheduleId) => {
    try {
        await apiClient.delete(`/schedules/${scheduleId}`);
    } catch (error) {
        throwApiError(error, 'Failed to delete training schedule. Please try again.');
    }
};

export const getTrainingRuns = async () => {
    try {
        const response = await apiClient.get(`/training-runs`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch training runs. Please try again.');
    }
};

export const getTrainingRunDetail = async (id) => {
    try {
        const response = await apiClient.get(`/training-runs/${id}`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch training run details. Please try again.');
    }
};

export const deleteTrainingDoc = async (docId) => {
    try {
        await apiClient.delete(`/training-docs/${docId}`);
    } catch (error) {
        throwApiError(error, 'Failed to delete document. Please try again.');
    }
};

export const uploadTrainingDoc = async (file) => {
    const formData = new FormData();
    formData.append('original_file', file);
    formData.append('name', file.name);

    try {
        await apiClient.post(`/training-docs`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
    } catch (error) {
        throwApiError(error, 'Failed to upload document. Please try again.');
    }
};

export const getTrainingStatus = async () => {
    try {
        const response = await apiClient.get(`/model-management/status`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch training status. Please try again.');
    }
};

export const getTrainingWindow = async () => {
    try {
        const response = await apiClient.get(`/training-window`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to check whether training is in progress.');
    }
};

export const stopTraining = async () => {
    try {
        const response = await apiClient.post(`/model-management/training/stop`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to stop training. Please try again.');
    }
};

export const getLLMPromptSettings = async () => {
    try {
        const response = await apiClient.get(`/llm-prompt-settings`);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to fetch LLM prompt settings. Please try again.');
    }
};

export const updateLLMPromptSettings = async (data) => {
    try {
        const response = await apiClient.patch(`/llm-prompt-settings`, data);
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to update LLM prompt settings. Please try again.');
    }
};

export const runManualTraining = async () => {
    try {
        const response = await apiClient.post(`/model-management/run-now`, {});
        return response.data;
    } catch (error) {
        throwApiError(error, 'Failed to start training process. Please try again.');
    }
};

import apiClient from '@/api/apiClient';
import { throwApiError } from '@/api/apiError';

const FALLBACK = 'Failed to load what is being processed. Please try again.';

export const getProcessingInProgress = async () => {
    try {
        const response = await apiClient.get('/cases/documents/processing');
        return response.data;
    } catch (error) {
        throwApiError(error, FALLBACK);
    }
};

/** One page of the documents whose latest run has ended. `state` is 'finished', 'error' or null for both. */
export const getProcessingEnded = async ({ page, state }) => {
    try {
        const params = state ? { page, state } : { page };
        const response = await apiClient.get('/cases/documents/processing/ended', { params });
        return response.data;
    } catch (error) {
        throwApiError(error, FALLBACK);
    }
};

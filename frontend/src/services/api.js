import axios from 'axios';

const api = axios.create({
    baseURL:
        import.meta.env.VITE_API_URL ||
        'http://localhost:8000/api'
});

api.interceptors.request.use(c => {
    const t = localStorage.getItem('resume_token');

    if (t) {
        c.headers.Authorization = `Bearer ${t}`;
    }

    return c;
});

api.interceptors.response.use(
    response => response,
    error => {
        const url = error.config?.url || '';
        const isAuthEndpoint = url.includes('/auth/login') || url.includes('/auth/register');

        if (error.response?.status === 401 && !isAuthEndpoint) {
            localStorage.removeItem('resume_token');
            window.dispatchEvent(new Event('auth:unauthorized'));
        }

        return Promise.reject(error);
    }
);

export function getErrorMessage(error, fallback = 'Something went wrong') {
    if (!error?.response) {
        return 'Cannot reach the server. Please make sure the backend is running on port 8000.';
    }

    const detail = error.response?.data?.detail;

    if (typeof detail === 'string' && detail.trim()) {
        return detail;
    }

    if (Array.isArray(detail) && detail.length > 0) {
        return detail
            .map(item => item?.msg || (typeof item === 'string' ? item : JSON.stringify(item)))
            .join(', ');
    }

    return fallback;
}

export default api;
import { logExecution } from '../utils/utils';
import { activeStore } from '$lib/state/active.svelte';

export const BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api';

function getAuthHeaders(): Record<string, string> {
	if (typeof window === 'undefined' || !window.localStorage) return {};
	const token = localStorage.getItem('superego_auth_token');
	return token ? { Authorization: `Bearer ${token}` } : {};
}

function encodeRelativePath(relativePath: string): string {
	return relativePath
		.split('/')
		.filter((segment) => segment.length > 0)
		.map((segment) => encodeURIComponent(segment))
		.join('/');
}

async function apiFetch<T>(url: string, options: RequestInit = {}, signal?: AbortSignal): Promise<T> {
	activeStore.clearGlobalError();

	try {
		const response = await fetch(url, {
			...options,
			signal,
			headers: {
				'Content-Type': 'application/json',
				Accept: 'application/json',
				...getAuthHeaders(),
				...options.headers
			}
		});

		if (!response.ok) {
			let errorMsg = `HTTP error! Status: ${response.status}`;
			try {
				const errorText = await response.text();
				try {
					const errorBody = JSON.parse(errorText);
					errorMsg += ` - ${errorBody.detail || JSON.stringify(errorBody)}`;
				} catch {
					errorMsg += ` - ${errorText}`;
				}
			} catch {
				/* Ignore */
			}
			throw new Error(errorMsg);
		}

		if (response.status === 204) {
			return undefined as T;
		}

		return (await response.json()) as T;
	} catch (error: unknown) {
		if (!(error instanceof DOMException && error.name === 'AbortError')) {
			console.error('API Fetch Error:', url, error);
			const errorMsg = error instanceof Error ? error.message : String(error);
			activeStore.setGlobalError(errorMsg || 'An unknown API error occurred.');
			throw error;
		}
		throw error;
	}
}

export const fetchConstitutionHierarchy = (signal?: AbortSignal): Promise<ConstitutionHierarchy> =>
	logExecution('Fetch constitution hierarchy', () =>
		apiFetch<ConstitutionHierarchy>(`${BASE_URL}/constitutions`, {}, signal)
	);

export const fetchConstitutionContent = (relativePath: string, signal?: AbortSignal): Promise<string> =>
	logExecution(`Fetch content for constitution ${relativePath}`, async () => {
		activeStore.clearGlobalError();
		const encodedPath = encodeRelativePath(relativePath);
		try {
			const response = await fetch(`${BASE_URL}/constitutions/${encodedPath}/content`, {
				signal,
				headers: { Accept: 'text/plain', ...getAuthHeaders() }
			});
			if (!response.ok) {
				const errorText = await response.text().catch(() => '');
				throw new Error(`HTTP error! Status: ${response.status}${errorText ? ` - ${errorText}` : ''}`);
			}
			return await response.text();
		} catch (error: unknown) {
			if (!(error instanceof DOMException && error.name === 'AbortError')) {
				const errorMsg = error instanceof Error ? error.message : String(error);
				activeStore.setGlobalError(errorMsg || 'Failed fetching constitution content.');
			}
			throw error;
		}
	});

export const submitConstitution = (
	payload: ConstitutionSubmission,
	signal?: AbortSignal
): Promise<SubmissionResponse> =>
	logExecution('Submit constitution for review', () =>
		apiFetch<SubmissionResponse>(
			`${BASE_URL}/constitutions`,
			{
				method: 'POST',
				body: JSON.stringify(payload)
			},
			signal
		)
	);

export const testConstitution = (
	constitutionText: string,
	userInput: string,
	signal?: AbortSignal
): Promise<{ status: string; response: string; validation: unknown }> =>
	logExecution('Test constitution in sandbox', () =>
		apiFetch<{ status: string; response: string; validation: unknown }>(
			`${BASE_URL}/constitutions/test`,
			{
				method: 'POST',
				body: JSON.stringify({
					constitution_text: constitutionText,
					user_input: userInput
				})
			},
			signal
		)
	);

export const fetchMarketplaceConstitutions = (
	filters?: {
		tags?: string[];
		search?: string;
		sort?: 'popular' | 'recent' | 'alphabetical';
	},
	signal?: AbortSignal
): Promise<any[]> => {
	const params = new URLSearchParams();
	if (filters?.tags?.length) {
		filters.tags.forEach((tag) => params.append('tag', tag));
	}
	if (filters?.search) {
		params.append('search', filters.search);
	}
	if (filters?.sort) {
		params.append('sort', filters.sort);
	}
	const queryString = params.toString() ? `?${params.toString()}` : '';
	return logExecution('Fetch marketplace constitutions', () =>
		apiFetch<any[]>(`${BASE_URL}/marketplace/constitutions${queryString}`, {}, signal)
	);
};

export const fetchMarketplaceConstitutionDetails = (
	constitutionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Fetch details for marketplace constitution ${constitutionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/marketplace/constitutions/${encodeURIComponent(constitutionId)}`,
			{},
			signal
		)
	);

export const toggleConstitutionStar = (
	constitutionId: string,
	shouldStar: boolean,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`${shouldStar ? 'Star' : 'Unstar'} constitution ${constitutionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/marketplace/constitutions/${encodeURIComponent(constitutionId)}/star`,
			{
				method: shouldStar ? 'POST' : 'DELETE'
			},
			signal
		)
	);

export const downloadConstitution = (
	constitutionId: string,
	signal?: AbortSignal
): Promise<string> =>
	logExecution(`Download constitution ${constitutionId}`, () =>
		apiFetch<string>(
			`${BASE_URL}/marketplace/constitutions/${encodeURIComponent(constitutionId)}/download`,
			{
				method: 'POST'
			},
			signal
		)
	);

export const getLatestHistory = (threadId: string, signal?: AbortSignal): Promise<HistoryEntry> =>
	logExecution(`Fetch latest history for thread ${threadId}`, () =>
		apiFetch<HistoryEntry>(`${BASE_URL}/threads/${encodeURIComponent(threadId)}/latest`, {}, signal)
	);

export const fetchPendingReviews = (signal?: AbortSignal): Promise<any[]> =>
	logExecution('Fetch pending constitution reviews', () =>
		apiFetch<any[]>(`${BASE_URL}/admin/reviews/pending`, {}, signal)
	);

export const fetchSubmissionDetails = (
	submissionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Fetch details for submission ${submissionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}`,
			{},
			signal
		)
	);

export const runSuperEgoCheck = (
	submissionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Run superego check for submission ${submissionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}/check`,
			{ method: 'POST' },
			signal
		)
	);

export const markSubmissionUnderReview = (
	submissionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Mark submission ${submissionId} under review`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}/update-status?status=under_review`,
			{ method: 'POST' },
			signal
		)
	);

export const approveSubmission = (
	submissionId: string,
	reviewData: {
		comment?: string;
		tags?: string[];
		isWhitelisted?: boolean;
	},
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Approve submission ${submissionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}/approve`,
			{
				method: 'POST',
				body: JSON.stringify(reviewData)
			},
			signal
		)
	);

export const rejectSubmission = (
	submissionId: string,
	reviewData: {
		comment: string;
		reason: 'inappropriate' | 'low_quality' | 'duplicate' | 'other';
	},
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Reject submission ${submissionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}/reject`,
			{
				method: 'POST',
				body: JSON.stringify(reviewData)
			},
			signal
		)
	);

export const requestSubmissionChanges = (
	submissionId: string,
	reviewData: {
		comment: string;
		reason: string;
	},
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Request changes for submission ${submissionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/admin/reviews/submissions/${encodeURIComponent(submissionId)}/request-changes`,
			{
				method: 'POST',
				body: JSON.stringify(reviewData)
			},
			signal
		)
	);

export const fetchConstitutionRelationships = (
	constitutionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Fetch relationships for constitution ${constitutionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/constitutions/${encodeURIComponent(constitutionId)}/relationships`,
			{},
			signal
		)
	);

export const fetchSimilarConstitutions = (
	text: string,
	signal?: AbortSignal
): Promise<any[]> =>
	logExecution('Fetch similar constitutions', () =>
		apiFetch<any[]>(
			`${BASE_URL}/constitutions/similar`,
			{
				method: 'POST',
				body: JSON.stringify({ text })
			},
			signal
		)
	);

export const fetchSimilarConstitutionsById = (
	id: string,
	signal?: AbortSignal
): Promise<any[]> =>
	logExecution(`Fetch similar constitutions for ID ${id}`, () =>
		apiFetch<any[]>(
			`${BASE_URL}/constitutions/${encodeURIComponent(id)}/similar`,
			{},
			signal
		)
	);

export const fetchTags = (signal?: AbortSignal): Promise<{ tag: string; count: number }[]> =>
	logExecution('Fetch available tags', () =>
		apiFetch<{ tag: string; count: number }[]>(`${BASE_URL}/tags`, {}, signal)
	);

export const fetchAnalyticsSummary = (
	constitutionId: string,
	signal?: AbortSignal
): Promise<any> =>
	logExecution(`Fetch analytics summary for ${constitutionId}`, () =>
		apiFetch<any>(
			`${BASE_URL}/analytics/summary/${encodeURIComponent(constitutionId)}`,
			{},
			signal
		)
	);

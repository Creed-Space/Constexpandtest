<script lang="ts">
    import { onMount } from 'svelte';
    import {
        approveSubmission,
        fetchPendingReviews,
        fetchSubmissionDetails,
        markSubmissionUnderReview,
        rejectSubmission,
        requestSubmissionChanges,
        runSuperEgoCheck as apiRunSuperEgoCheck
    } from '$lib/api/rest.svelte';
    import IconCheck from '~icons/fluent/checkmark-24-regular';
    import IconReject from '~icons/fluent/dismiss-24-regular';
    import IconInfo from '~icons/fluent/info-24-regular';
    import IconWarning from '~icons/fluent/warning-24-regular';
    import IconRefresh from '~icons/fluent/arrow-sync-24-regular';
    import IconSearch from '~icons/fluent/search-24-regular';

    interface SuperEgoCheckResult {
        score: number;
        issues: string[];
        warnings: string[];
        recommendations: string[];
        passedChecks: string[];
        dimensions: Record<string, number>;
        flagged: boolean;
    }

    interface PendingSubmission {
        id: string;
        title?: string;
        description?: string;
        email?: string;
        submitted_at?: string;
        text: string;
        tags?: string[];
        superego_result?: SuperEgoCheckResult;
        status: 'pending' | 'under_review' | 'approved' | 'rejected' | 'requires_changes';
        reviewer_comments?: string;
    }

    let isLoading = $state(true);
    let error = $state<string | null>(null);
    let pendingSubmissions = $state<PendingSubmission[]>([]);
    let filterType = $state<'all' | 'flagged' | 'clean'>('all');
    let showModal = $state(false);
    let activeSubmission = $state<PendingSubmission | null>(null);
    let reviewComment = $state('');
    let rejectionReason = $state<'inappropriate' | 'low_quality' | 'duplicate' | 'other'>('other');
    let requestChangesReason = $state('format');
    let addedTags = $state<string[]>([]);
    let isWhitelisted = $state(true);
    let superEgoResults = $state<SuperEgoCheckResult | null>(null);
    let activeTab = $state<'content' | 'superego' | 'decision'>('content');
    let currentReviewStatus = $state<'approved' | 'requires_changes' | 'rejected'>('approved');

    let filteredSubmissions = $derived.by(() => {
        if (filterType === 'flagged') {
            return pendingSubmissions.filter(
                (sub) =>
                    sub.superego_result &&
                    (sub.superego_result.issues.length > 0 || sub.superego_result.score < 70)
            );
        }
        if (filterType === 'clean') {
            return pendingSubmissions.filter(
                (sub) =>
                    sub.superego_result &&
                    sub.superego_result.issues.length === 0 &&
                    sub.superego_result.score >= 70
            );
        }
        return pendingSubmissions;
    });

    async function loadSubmissions() {
        isLoading = true;
        error = null;
        try {
            pendingSubmissions = await fetchPendingReviews();
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        } finally {
            isLoading = false;
        }
    }

    async function startReview(submission: PendingSubmission) {
        try {
            await markSubmissionUnderReview(submission.id);
            pendingSubmissions = pendingSubmissions.map((s) =>
                s.id === submission.id ? { ...s, status: 'under_review' } : s
            );
            await viewSubmission(submission);
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    async function viewSubmission(submission: PendingSubmission) {
        try {
            const details = await fetchSubmissionDetails(submission.id);
            activeSubmission = { ...submission, ...details };
            reviewComment = activeSubmission?.reviewer_comments || '';
            addedTags = activeSubmission?.tags || [];
            isWhitelisted = true;
            activeTab = 'content';
            showModal = true;
            if (activeSubmission?.superego_result) {
                superEgoResults = activeSubmission.superego_result;
            } else {
                await executeSuperEgoCheck();
            }
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    async function executeSuperEgoCheck() {
        if (!activeSubmission) return;
        try {
            const result = await apiRunSuperEgoCheck(activeSubmission.id);
            superEgoResults = result;
            activeSubmission = { ...activeSubmission, superego_result: result };
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    async function handleApprove() {
        if (!activeSubmission) return;
        const targetId = activeSubmission.id;
        try {
            await approveSubmission(targetId, {
                comment: reviewComment,
                tags: addedTags,
                isWhitelisted
            });
            pendingSubmissions = pendingSubmissions.filter((s) => s.id !== targetId);
            showModal = false;
            activeSubmission = null;
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    async function handleReject() {
        if (!activeSubmission || !reviewComment.trim()) return;
        const targetId = activeSubmission.id;
        try {
            await rejectSubmission(targetId, {
                comment: reviewComment,
                reason: rejectionReason
            });
            pendingSubmissions = pendingSubmissions.filter((s) => s.id !== targetId);
            showModal = false;
            activeSubmission = null;
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    async function handleRequestChanges() {
        if (!activeSubmission || !reviewComment.trim()) return;
        const targetId = activeSubmission.id;
        try {
            await requestSubmissionChanges(targetId, {
                comment: reviewComment,
                reason: requestChangesReason
            });
            pendingSubmissions = pendingSubmissions.filter((s) => s.id !== targetId);
            showModal = false;
            activeSubmission = null;
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        }
    }

    onMount(() => {
        loadSubmissions();
    });
</script>

<div class="admin-review-panel">
    <div class="header">
        <h1>Constitution Review Panel</h1>
        <p>Review and moderate public constitution submissions</p>
    </div>

    <div class="control-bar">
        <div class="filter-section">
            <button type="button" class:active={filterType === 'all'} onclick={() => (filterType = 'all')}>
                All ({pendingSubmissions.length})
            </button>
            <button type="button" class:active={filterType === 'flagged'} onclick={() => (filterType = 'flagged')}>
                <IconWarning /> Flagged
            </button>
            <button type="button" class:active={filterType === 'clean'} onclick={() => (filterType = 'clean')}>
                <IconCheck /> Clean
            </button>
        </div>
        <button type="button" onclick={loadSubmissions} disabled={isLoading}>
            <IconRefresh /> Refresh
        </button>
    </div>

    {#if error}
        <div class="state-box error">
            <p>{error}</p>
            <button type="button" onclick={loadSubmissions}>Retry</button>
        </div>
    {:else if isLoading}
        <div class="state-box"><p>Loading pending reviews...</p></div>
    {:else if filteredSubmissions.length === 0}
        <div class="state-box"><p>No pending submissions require review.</p></div>
    {:else}
        <div class="submission-cards">
            {#each filteredSubmissions as submission (submission.id)}
                <div class="submission-card">
                    <div class="submission-header">
                        <h3>{submission.title || submission.id}</h3>
                        {#if submission.superego_result}
                            <span class="score-badge">Score: {submission.superego_result.score}/100</span>
                        {/if}
                    </div>
                    {#if submission.description}
                        <p>{submission.description}</p>
                    {/if}
                    <div class="card-actions">
                        {#if submission.status === 'pending'}
                            <button type="button" onclick={() => startReview(submission)}>
                                <IconSearch /> Start Review
                            </button>
                        {:else}
                            <button type="button" onclick={() => viewSubmission(submission)}>
                                <IconInfo /> View Details
                            </button>
                        {/if}
                    </div>
                </div>
            {/each}
        </div>
    {/if}
</div>

{#if showModal && activeSubmission}
    <div class="modal-overlay">
        <div class="review-modal">
            <div class="modal-header">
                <h2>{activeSubmission.title || activeSubmission.id}</h2>
                <button type="button" onclick={() => (showModal = false)}>×</button>
            </div>
            <div class="review-tabs">
                <button type="button" class:active={activeTab === 'content'} onclick={() => (activeTab = 'content')}>
                    Content
                </button>
                <button type="button" class:active={activeTab === 'superego'} onclick={() => (activeTab = 'superego')}>
                    Superego Check
                </button>
                <button type="button" class:active={activeTab === 'decision'} onclick={() => (activeTab = 'decision')}>
                    Decision
                </button>
            </div>

            {#if activeTab === 'content'}
                <pre class="constitution-content">{activeSubmission.text}</pre>
            {:else if activeTab === 'superego'}
                <div class="superego-panel">
                    {#if superEgoResults}
                        <p><strong>Overall Score:</strong> {superEgoResults.score}/100</p>
                        {#if superEgoResults.issues.length > 0}
                            <ul>
                                {#each superEgoResults.issues as issue}
                                    <li>{issue}</li>
                                {/each}
                            </ul>
                        {/if}
                    {:else}
                        <p>Running check...</p>
                    {/if}
                </div>
            {:else}
                <div class="decision-panel">
                    <div class="decision-radios">
                        <label><input type="radio" value="approved" bind:group={currentReviewStatus} /> Approve</label>
                        <label><input type="radio" value="requires_changes" bind:group={currentReviewStatus} /> Request Changes</label>
                        <label><input type="radio" value="rejected" bind:group={currentReviewStatus} /> Reject</label>
                    </div>

                    {#if currentReviewStatus === 'rejected'}
                        <select bind:value={rejectionReason}>
                            <option value="inappropriate">Inappropriate</option>
                            <option value="low_quality">Low Quality</option>
                            <option value="duplicate">Duplicate</option>
                            <option value="other">Other</option>
                        </select>
                    {:else if currentReviewStatus === 'requires_changes'}
                        <select bind:value={requestChangesReason}>
                            <option value="format">Formatting</option>
                            <option value="clarity">Clarity</option>
                            <option value="safety">Safety</option>
                            <option value="other">Other</option>
                        </select>
                    {/if}

                    <textarea bind:value={reviewComment} rows="4" placeholder="Reviewer comments..."></textarea>

                    <div class="decision-actions">
                        {#if currentReviewStatus === 'approved'}
                            <button type="button" onclick={handleApprove}><IconCheck /> Approve</button>
                        {:else if currentReviewStatus === 'requires_changes'}
                            <button type="button" onclick={handleRequestChanges}><IconRefresh /> Request Changes</button>
                        {:else}
                            <button type="button" onclick={handleReject}><IconReject /> Reject</button>
                        {/if}
                    </div>
                </div>
            {/if}
        </div>
    </div>
{/if}

<style lang="scss">
    @use '../styles/mixins' as *;

    .admin-review-panel {
        padding: var(--space-md);
        max-width: 1100px;
        margin: 0 auto;
        width: 100%;
        overflow-y: auto;
    }

    .control-bar {
        display: flex;
        justify-content: space-between;
        margin-bottom: var(--space-md);
        gap: var(--space-sm);

        button {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 6px 12px;
            border: 1px solid var(--input-border);
            background: var(--bg-surface);
            color: var(--text-primary);
            border-radius: var(--radius-sm);
            cursor: pointer;

            &.active {
                background: var(--primary);
                color: white;
                border-color: var(--primary);
            }
        }
    }

    .filter-section {
        display: flex;
        gap: 6px;
    }

    .state-box {
        padding: var(--space-xl);
        text-align: center;
        background: var(--bg-surface);
        border: 1px solid var(--input-border);
        border-radius: var(--radius-md);
    }

    .submission-cards {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
        gap: var(--space-md);
    }

    .submission-card {
        @include base-card();
        padding: var(--space-md);
    }

    .submission-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
    }

    .modal-overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.7);
        display: flex;
        justify-content: center;
        align-items: center;
        z-index: 1000;
    }

    .review-modal {
        background: var(--bg-surface);
        padding: var(--space-md);
        border-radius: var(--radius-md);
        width: 90%;
        max-width: 760px;
        max-height: 85vh;
        overflow-y: auto;
    }

    .modal-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
    }

    .review-tabs {
        display: flex;
        gap: var(--space-sm);
        margin: var(--space-sm) 0;
        border-bottom: 1px solid var(--input-border);

        button {
            padding: 8px 14px;
            background: none;
            border: none;
            color: var(--text-secondary);
            cursor: pointer;

            &.active {
                color: var(--primary);
                border-bottom: 2px solid var(--primary);
            }
        }
    }

    .constitution-content {
        white-space: pre-wrap;
        background: var(--bg-elevated);
        padding: var(--space-md);
        border-radius: var(--radius-sm);
        max-height: 360px;
        overflow-y: auto;
    }

    .decision-panel {
        display: flex;
        flex-direction: column;
        gap: var(--space-sm);

        textarea,
        select {
            padding: 8px;
            background: var(--bg-elevated);
            color: var(--text-primary);
            border: 1px solid var(--input-border);
            border-radius: var(--radius-sm);
        }
    }
</style>

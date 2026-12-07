<script lang="ts">
    import { constitutionStore } from '$lib/state/constitutions.svelte';
    import IconInfo from '~icons/fluent/info-24-regular';
    import IconCheck from '~icons/fluent/checkmark-circle-24-regular';
    import IconWarning from '~icons/fluent/warning-24-regular';
    import IconPending from '~icons/fluent/clock-24-regular';
    import ConstitutionInfoModal from './ConstitutionInfoModal.svelte';

    let showInfoModal = $state(false);
    let modalTitle = $state('');
    let modalDescription = $state<string | undefined>(undefined);
    let modalContent = $state<string | undefined>(undefined);

    let submissionEntries = $derived.by(() =>
        constitutionStore
            .getSubmissionsWithMetadata()
            .filter(
                (
                    entry
                ): entry is {
                    key: string;
                    constitution: LocalConstitutionMetadata;
                    status: {
                        timestamp: string;
                        status: 'pending' | 'approved' | 'rejected';
                        message?: string;
                    };
                } => entry.constitution !== null
            )
    );

    function viewConstitutionDetails(constitution: LocalConstitutionMetadata) {
        modalTitle = constitution.title;
        modalDescription = 'Submitted Constitution';
        modalContent = constitution.text;
        showInfoModal = true;
    }

    function formatDate(timestamp: string): string {
        const date = new Date(timestamp);
        return Number.isNaN(date.getTime()) ? timestamp : date.toLocaleString();
    }
</script>

<div class="submissions-page">
    <h2>My Constitution Submissions</h2>

    {#if submissionEntries.length === 0}
        <div class="empty-state">
            <p>You have not submitted any constitutions for review yet.</p>
        </div>
    {:else}
        <div class="submissions-list">
            {#each submissionEntries as entry (entry.key)}
                <div
                    class="submission-card"
                    class:approved={entry.status.status === 'approved'}
                    class:rejected={entry.status.status === 'rejected'}
                >
                    <div class="submission-header">
                        <div class="status-indicator {entry.status.status}">
                            {#if entry.status.status === 'approved'}
                                <IconCheck />
                            {:else if entry.status.status === 'rejected'}
                                <IconWarning />
                            {:else}
                                <IconPending />
                            {/if}
                            <span>
                                {entry.status.status.charAt(0).toUpperCase() +
                                    entry.status.status.slice(1)}
                            </span>
                        </div>
                        <span class="submission-date">
                            Submitted: {formatDate(entry.status.timestamp)}
                        </span>
                    </div>
                    <h3 class="constitution-title">{entry.constitution.title}</h3>
                    {#if entry.status.message}
                        <p class="status-message">{entry.status.message}</p>
                    {/if}
                    <div class="card-actions">
                        <button
                            type="button"
                            class="view-details-btn"
                            onclick={() => viewConstitutionDetails(entry.constitution)}
                        >
                            <IconInfo /> View Details
                        </button>
                    </div>
                </div>
            {/each}
        </div>
    {/if}
</div>

{#if showInfoModal}
    <ConstitutionInfoModal
        title={modalTitle}
        description={modalDescription}
        content={modalContent}
        onClose={() => (showInfoModal = false)}
    />
{/if}

<style lang="scss">
    @use '../styles/mixins' as *;

    .submissions-page {
        padding: var(--space-md);
        max-width: 800px;
        margin: 0 auto;
        width: 100%;
        overflow-y: auto;
    }

    .empty-state {
        text-align: center;
        padding: var(--space-xl);
        color: var(--text-secondary);
        border: 1px dashed var(--input-border);
        border-radius: var(--radius-md);
        background-color: var(--bg-surface);
    }

    .submissions-list {
        display: flex;
        flex-direction: column;
        gap: var(--space-md);
    }

    .submission-card {
        @include base-card();
        padding: var(--space-md);
        border-left: 4px solid var(--warning);

        &.approved {
            border-left-color: var(--success);
        }

        &.rejected {
            border-left-color: var(--error);
        }
    }

    .submission-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: var(--space-sm);
    }

    .status-indicator {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-weight: 600;
    }

    .card-actions {
        display: flex;
        justify-content: flex-end;
    }

    .view-details-btn {
        @include icon-button($padding: var(--space-xs) var(--space-sm));
        display: inline-flex;
        align-items: center;
        gap: 6px;
        color: var(--primary);
    }
</style>

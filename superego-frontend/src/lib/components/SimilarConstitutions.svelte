<script lang="ts">
    import { onMount } from 'svelte';
    import { constitutionStore } from '$lib/state/constitutions.svelte';
    import {
        fetchConstitutionContent,
        fetchSimilarConstitutions,
        fetchSimilarConstitutionsById
    } from '$lib/api/rest.svelte';
    import ConstitutionInfoModal from './ConstitutionInfoModal.svelte';
    import IconInfo from '~icons/fluent/info-24-regular';
    import IconStar from '~icons/fluent/star-24-regular';
    import IconStarFilled from '~icons/fluent/star-24-filled';
    import IconCopy from '~icons/fluent/copy-24-regular';

    interface SimilarConstitution {
        id: string;
        title: string;
        similarity: number;
        author: string;
        description?: string;
        excerpt?: string;
        tags?: string[];
        source: 'local' | 'marketplace';
        isStarred?: boolean;
    }

    let { sourceId = null }: { sourceId?: string | null } = $props();

    let isLoading = $state(true);
    let error = $state<string | null>(null);
    let allResults = $state<SimilarConstitution[]>([]);
    let selectedConstitution = $state<SimilarConstitution | null>(null);
    let showInfoModal = $state(false);
    let selectedConstitutionContent = $state<string | null>(null);
    let contentIsLoading = $state(false);
    let selectedSourceId = $state<string | null>(null);

    let filterSource = $state<'all' | 'mine' | 'marketplace'>('all');
    let similarityThreshold = $state(0.5);

    let filteredConstitutions = $derived.by(() => {
        return allResults
            .filter((item) => {
                if (filterSource === 'mine' && item.source !== 'local') return false;
                if (filterSource === 'marketplace' && item.source !== 'marketplace') return false;
                return item.similarity >= similarityThreshold;
            })
            .sort((a, b) => b.similarity - a.similarity);
    });

    async function loadSimilarByText(text: string) {
        isLoading = true;
        error = null;
        try {
            allResults = await fetchSimilarConstitutions(text);
        } catch (err) {
            error = `Failed to find similar constitutions: ${err instanceof Error ? err.message : String(err)}`;
        } finally {
            isLoading = false;
        }
    }

    async function loadSimilarById(id: string) {
        if (!id) return;
        isLoading = true;
        error = null;
        try {
            allResults = await fetchSimilarConstitutionsById(id);
        } catch (err) {
            error = `Failed to find similar constitutions: ${err instanceof Error ? err.message : String(err)}`;
        } finally {
            isLoading = false;
        }
    }

    async function viewConstitutionDetails(constitution: SimilarConstitution) {
        selectedConstitution = constitution;
        contentIsLoading = true;
        try {
            if (constitution.source === 'local') {
                const localConst = constitutionStore.localConstitutions.find(
                    (c) => c.localStorageKey === constitution.id
                );
                selectedConstitutionContent = localConst?.text || 'Content not found';
            } else {
                selectedConstitutionContent = await fetchConstitutionContent(constitution.id);
            }
            showInfoModal = true;
        } catch (err) {
            error = `Failed to load content: ${err instanceof Error ? err.message : String(err)}`;
        } finally {
            contentIsLoading = false;
        }
    }

    async function forkConstitution(constitution: SimilarConstitution, event: MouseEvent) {
        event.stopPropagation();
        try {
            const text =
                selectedConstitutionContent ||
                (await fetchConstitutionContent(constitution.id));
            constitutionStore.addItem(`Fork of ${constitution.title}`, text);
        } catch (err) {
            error = `Failed to fork constitution: ${err instanceof Error ? err.message : String(err)}`;
        }
    }

    function toggleStar(constitution: SimilarConstitution, event: MouseEvent) {
        event.stopPropagation();
        allResults = allResults.map((item) =>
            item.id === constitution.id ? { ...item, isStarred: !item.isStarred } : item
        );
    }

    function formatSimilarity(value: number): string {
        return `${Math.round(value * 100)}%`;
    }

    onMount(async () => {
        selectedSourceId = sourceId;
        if (sourceId) {
            const userConstitution = constitutionStore.localConstitutions.find(
                (c) => c.localStorageKey === sourceId
            );
            if (userConstitution) {
                await loadSimilarByText(userConstitution.text);
            } else {
                await loadSimilarById(sourceId);
            }
        } else {
            const recent = [...constitutionStore.localConstitutions].sort(
                (a, b) =>
                    new Date(b.lastUpdated || 0).getTime() -
                    new Date(a.lastUpdated || 0).getTime()
            );
            if (recent.length > 0) {
                selectedSourceId = recent[0].localStorageKey;
                await loadSimilarByText(recent[0].text);
            } else {
                error = 'Save a local constitution first to compare similar frameworks.';
                isLoading = false;
            }
        }
    });
</script>

<div class="similar-constitutions">
    <h2>Constitutions Similar to Yours</h2>

    <div class="filter-controls">
        <div class="filter-buttons">
            <button type="button" class:active={filterSource === 'all'} onclick={() => (filterSource = 'all')}>
                All
            </button>
            <button type="button" class:active={filterSource === 'mine'} onclick={() => (filterSource = 'mine')}>
                My Constitutions
            </button>
            <button
                type="button"
                class:active={filterSource === 'marketplace'}
                onclick={() => (filterSource = 'marketplace')}
            >
                Marketplace
            </button>
        </div>

        <label class="threshold-filter">
            <span>Minimum Similarity: {formatSimilarity(similarityThreshold)}</span>
            <input type="range" min="0" max="1" step="0.05" bind:value={similarityThreshold} />
        </label>
    </div>

    {#if isLoading}
        <div class="state-box"><p>Finding similar constitutions...</p></div>
    {:else if error}
        <div class="state-box">
            <p>{error}</p>
            {#if selectedSourceId}
                <button type="button" onclick={() => loadSimilarById(selectedSourceId || '')}>Retry</button>
            {/if}
        </div>
    {:else if filteredConstitutions.length === 0}
        <div class="state-box"><p>No similar constitutions matched your threshold.</p></div>
    {:else}
        <div class="constitution-list">
            {#each filteredConstitutions as constitution (constitution.id)}
                <div
                    class="constitution-card"
                    role="button"
                    tabindex="0"
                    onclick={() => viewConstitutionDetails(constitution)}
                    onkeydown={(e) => e.key === 'Enter' && viewConstitutionDetails(constitution)}
                >
                    <span class="similarity-badge">{formatSimilarity(constitution.similarity)}</span>
                    <h3>{constitution.title}</h3>
                    <div class="author">By: {constitution.author}</div>
                    {#if constitution.description}
                        <p>{constitution.description}</p>
                    {/if}
                    <div class="card-actions">
                        <button
                            type="button"
                            onclick={(e) => {
                                e.stopPropagation();
                                viewConstitutionDetails(constitution);
                            }}
                        >
                            <IconInfo /> Details
                        </button>
                        {#if constitution.source === 'marketplace'}
                            <button type="button" onclick={(e) => forkConstitution(constitution, e)}>
                                <IconCopy /> Fork
                            </button>
                        {/if}
                        <button type="button" onclick={(e) => toggleStar(constitution, e)}>
                            {#if constitution.isStarred}
                                <IconStarFilled />
                            {:else}
                                <IconStar />
                            {/if}
                        </button>
                    </div>
                </div>
            {/each}
        </div>
    {/if}
</div>

{#if showInfoModal && selectedConstitution}
    <ConstitutionInfoModal
        title={selectedConstitution.title}
        description={`Similarity: ${formatSimilarity(selectedConstitution.similarity)}`}
        content={selectedConstitutionContent || ''}
        isLoading={contentIsLoading}
        constitutionId={selectedConstitution.id}
        onClose={() => (showInfoModal = false)}
    />
{/if}

<style lang="scss">
    @use '../styles/mixins' as *;

    .similar-constitutions {
        padding: var(--space-md);
        max-width: 1100px;
        margin: 0 auto;
        width: 100%;
        overflow-y: auto;
    }

    .filter-controls {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: var(--space-md);
        flex-wrap: wrap;
        padding: var(--space-md);
        background-color: var(--bg-elevated);
        border-radius: var(--radius-md);
        margin-bottom: var(--space-lg);
    }

    .filter-buttons {
        display: flex;
        gap: var(--space-xs);

        button {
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

    .threshold-filter {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.9rem;
    }

    .state-box {
        padding: var(--space-xl);
        text-align: center;
        background: var(--bg-surface);
        border: 1px solid var(--input-border);
        border-radius: var(--radius-md);
    }

    .constitution-list {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
        gap: var(--space-md);
    }

    .constitution-card {
        @include base-card();
        padding: var(--space-md);
        position: relative;
        cursor: pointer;
    }

    .similarity-badge {
        position: absolute;
        top: 12px;
        right: 12px;
        background: var(--primary);
        color: white;
        padding: 2px 8px;
        border-radius: var(--radius-pill);
        font-size: 0.8rem;
    }

    .card-actions {
        display: flex;
        justify-content: flex-end;
        gap: var(--space-xs);
        margin-top: var(--space-sm);

        button {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            padding: 4px 10px;
            border: 1px solid var(--input-border);
            background: var(--bg-elevated);
            color: var(--text-primary);
            border-radius: var(--radius-sm);
            cursor: pointer;
        }
    }
</style>

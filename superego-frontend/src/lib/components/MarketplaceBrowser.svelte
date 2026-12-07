<script lang="ts">
    import { onMount } from 'svelte';
    import {
        fetchMarketplaceConstitutionDetails,
        fetchMarketplaceConstitutions,
        fetchTags,
        toggleConstitutionStar
    } from '$lib/api/rest.svelte';
    import IconStar from '~icons/fluent/star-24-regular';
    import IconStarFilled from '~icons/fluent/star-24-filled';
    import IconSearch from '~icons/fluent/search-24-regular';
    import IconClear from '~icons/fluent/dismiss-24-regular';
    import IconGraph from '~icons/fluent/data-trending-24-regular';
    import ConstitutionInfoModal from './ConstitutionInfoModal.svelte';
    import ConstitutionRelationshipGraph from './ConstitutionRelationshipGraph.svelte';

    interface MarketplaceConstitution {
        id: string;
        title: string;
        description?: string;
        author?: string;
        tags: string[];
        createdAt: string;
        analytics: ConstitutionAnalytics;
        isStarredByUser?: boolean;
    }

    let isLoading = $state(true);
    let isLoadingTags = $state(true);
    let error = $state<string | null>(null);
    let marketplaceConstitutions = $state<MarketplaceConstitution[]>([]);
    let searchQuery = $state('');
    let selectedTags = $state<string[]>([]);
    let availableTags = $state<{ tag: string; count: number }[]>([]);
    let sortBy = $state<'popular' | 'recent' | 'alphabetical'>('popular');
    let showGraphView = $state(false);
    let selectedConstitutionId = $state<string | null>(null);

    let showModal = $state(false);
    let modalData = $state<{
        title: string;
        description?: string;
        content?: string;
    } | null>(null);

    let filteredConstitutions = $derived.by(() => {
        let filtered = [...marketplaceConstitutions];
        if (searchQuery.trim()) {
            const q = searchQuery.toLowerCase();
            filtered = filtered.filter(
                (c) =>
                    c.title.toLowerCase().includes(q) ||
                    (c.description && c.description.toLowerCase().includes(q)) ||
                    c.tags.some((t) => t.toLowerCase().includes(q))
            );
        }
        if (selectedTags.length > 0) {
            filtered = filtered.filter((c) =>
                selectedTags.every((tag) => c.tags.includes(tag))
            );
        }
        if (sortBy === 'recent') {
            filtered.sort(
                (a, b) =>
                    new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
            );
        } else if (sortBy === 'alphabetical') {
            filtered.sort((a, b) => a.title.localeCompare(b.title));
        } else {
            filtered.sort(
                (a, b) => (b.analytics?.stars || 0) - (a.analytics?.stars || 0)
            );
        }
        return filtered;
    });

    function toggleTag(tag: string) {
        selectedTags = selectedTags.includes(tag)
            ? selectedTags.filter((t) => t !== tag)
            : [...selectedTags, tag];
    }

    async function handleToggleStar(constitutionId: string, event: MouseEvent) {
        event.stopPropagation();
        const target = marketplaceConstitutions.find((c) => c.id === constitutionId);
        if (!target) return;
        const nextStarred = !target.isStarredByUser;
        marketplaceConstitutions = marketplaceConstitutions.map((c) =>
            c.id === constitutionId
                ? {
                      ...c,
                      isStarredByUser: nextStarred,
                      analytics: {
                          ...c.analytics,
                          stars: Math.max(0, (c.analytics.stars || 0) + (nextStarred ? 1 : -1))
                      }
                  }
                : c
        );
        try {
            await toggleConstitutionStar(constitutionId, nextStarred);
        } catch {
            /* Keep local state preview if unauthenticated */
        }
    }

    async function viewConstitutionDetails(constitution: MarketplaceConstitution) {
        selectedConstitutionId = constitution.id;
        try {
            const details = await fetchMarketplaceConstitutionDetails(constitution.id);
            modalData = {
                title: details.title || constitution.title,
                description: details.description || constitution.description,
                content: details.text || ''
            };
        } catch {
            modalData = {
                title: constitution.title,
                description: constitution.description,
                content: constitution.description || ''
            };
        }
        showModal = true;
    }

    function clearFilters() {
        searchQuery = '';
        selectedTags = [];
    }

    function formatDate(dateString: string): string {
        const d = new Date(dateString);
        return Number.isNaN(d.getTime()) ? dateString : d.toLocaleDateString();
    }

    async function loadMarketplace() {
        isLoading = true;
        error = null;
        try {
            availableTags = await fetchTags();
            isLoadingTags = false;
            marketplaceConstitutions = await fetchMarketplaceConstitutions();
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        } finally {
            isLoadingTags = false;
            isLoading = false;
        }
    }

    onMount(() => {
        loadMarketplace();
    });
</script>

<div class="marketplace-browser">
    <div class="header">
        <h1>Constitution Marketplace</h1>
        <p class="subtitle">Browse and discover community-approved constitutions</p>
    </div>

    <div class="view-toggle">
        <button type="button" class:active={!showGraphView} onclick={() => (showGraphView = false)}>
            List View
        </button>
        <button type="button" class:active={showGraphView} onclick={() => (showGraphView = true)}>
            <IconGraph /> Relationship Graph
        </button>
    </div>

    {#if !showGraphView}
        <div class="controls">
            <div class="search-box">
                <IconSearch />
                <input
                    type="text"
                    bind:value={searchQuery}
                    placeholder="Search constitutions..."
                />
                {#if searchQuery}
                    <button type="button" onclick={() => (searchQuery = '')} aria-label="Clear search">
                        <IconClear />
                    </button>
                {/if}
            </div>

            <div class="sort-control">
                <label for="sort-select">Sort by:</label>
                <select id="sort-select" bind:value={sortBy}>
                    <option value="popular">Most Popular</option>
                    <option value="recent">Most Recent</option>
                    <option value="alphabetical">Alphabetical</option>
                </select>
            </div>
        </div>

        {#if !isLoadingTags && availableTags.length > 0}
            <div class="tags-list">
                {#each availableTags as tagData (tagData.tag)}
                    <button
                        type="button"
                        class="tag-button"
                        class:selected={selectedTags.includes(tagData.tag)}
                        onclick={() => toggleTag(tagData.tag)}
                    >
                        {tagData.tag} ({tagData.count})
                    </button>
                {/each}
            </div>
        {/if}

        {#if isLoading}
            <div class="state-box"><p>Loading marketplace...</p></div>
        {:else if error}
            <div class="state-box">
                <p>Error: {error}</p>
                <button type="button" onclick={loadMarketplace}>Retry</button>
            </div>
        {:else if filteredConstitutions.length === 0}
            <div class="state-box">
                <p>No approved marketplace constitutions matched your criteria.</p>
                {#if searchQuery || selectedTags.length > 0}
                    <button type="button" onclick={clearFilters}>Clear Filters</button>
                {/if}
            </div>
        {:else}
            <div class="constitution-grid">
                {#each filteredConstitutions as constitution (constitution.id)}
                    <div
                        class="constitution-card"
                        role="button"
                        tabindex="0"
                        onclick={() => viewConstitutionDetails(constitution)}
                        onkeydown={(e) => e.key === 'Enter' && viewConstitutionDetails(constitution)}
                    >
                        <div class="card-header">
                            <h3>{constitution.title}</h3>
                            <button
                                type="button"
                                class="star-button"
                                onclick={(e) => handleToggleStar(constitution.id, e)}
                            >
                                {#if constitution.isStarredByUser}
                                    <IconStarFilled />
                                {:else}
                                    <IconStar />
                                {/if}
                                <span>{constitution.analytics?.stars ?? 0}</span>
                            </button>
                        </div>
                        {#if constitution.description}
                            <p>{constitution.description}</p>
                        {/if}
                        <div class="card-meta">
                            <span>By: {constitution.author || 'Anonymous'}</span>
                            <span>Added: {formatDate(constitution.createdAt)}</span>
                        </div>
                    </div>
                {/each}
            </div>
        {/if}
    {:else}
        <div class="graph-area">
            <ConstitutionRelationshipGraph
                constitutionId={selectedConstitutionId}
                width={900}
                height={520}
            />
        </div>
    {/if}
</div>

{#if showModal && modalData}
    <ConstitutionInfoModal
        title={modalData.title}
        description={modalData.description}
        content={modalData.content}
        constitutionId={selectedConstitutionId}
        onClose={() => (showModal = false)}
    />
{/if}

<style lang="scss">
    @use '../styles/mixins' as *;

    .marketplace-browser {
        padding: var(--space-md);
        max-width: 1200px;
        margin: 0 auto;
        width: 100%;
        overflow-y: auto;
    }

    .header {
        text-align: center;
        margin-bottom: var(--space-md);
    }

    .view-toggle {
        display: flex;
        justify-content: center;
        gap: var(--space-sm);
        margin-bottom: var(--space-md);

        button {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 16px;
            background: var(--bg-surface);
            color: var(--text-primary);
            border: 1px solid var(--input-border);
            border-radius: var(--radius-md);
            cursor: pointer;

            &.active {
                background: var(--primary);
                color: white;
                border-color: var(--primary);
            }
        }
    }

    .controls {
        display: flex;
        gap: var(--space-md);
        margin-bottom: var(--space-md);
        flex-wrap: wrap;
    }

    .search-box {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 12px;
        border: 1px solid var(--input-border);
        border-radius: var(--radius-md);
        background: var(--bg-surface);

        input {
            flex: 1;
            border: none;
            background: transparent;
            color: var(--text-primary);
            outline: none;
        }

        button {
            background: none;
            border: none;
            color: var(--text-secondary);
            cursor: pointer;
        }
    }

    .tags-list {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: var(--space-md);
    }

    .tag-button {
        padding: 4px 10px;
        border: 1px solid var(--input-border);
        border-radius: var(--radius-pill);
        background: var(--bg-surface);
        color: var(--text-primary);
        cursor: pointer;

        &.selected {
            background: var(--primary);
            color: white;
            border-color: var(--primary);
        }
    }

    .state-box {
        text-align: center;
        padding: var(--space-xl);
        background: var(--bg-surface);
        border: 1px solid var(--input-border);
        border-radius: var(--radius-md);
    }

    .constitution-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
        gap: var(--space-md);
    }

    .constitution-card {
        @include base-card();
        padding: var(--space-md);
        cursor: pointer;
    }

    .card-header {
        display: flex;
        justify-content: space-between;
        align-items: center;

        h3 {
            margin: 0;
            font-size: 1.1rem;
        }
    }

    .star-button {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: none;
        border: none;
        color: var(--text-primary);
        cursor: pointer;
    }

    .card-meta {
        display: flex;
        justify-content: space-between;
        font-size: 0.8rem;
        color: var(--text-secondary);
        margin-top: var(--space-sm);
    }

    .graph-area {
        height: 540px;
        border: 1px solid var(--input-border);
        border-radius: var(--radius-md);
    }
</style>

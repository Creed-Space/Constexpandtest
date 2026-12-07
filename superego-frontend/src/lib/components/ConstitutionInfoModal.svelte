<script lang="ts">
    import { fade } from 'svelte/transition';
    import IconClose from '~icons/fluent/dismiss-24-regular';
    import { marked } from 'marked';
    import DOMPurify from 'dompurify';
    import ConstitutionRelationshipGraph from './ConstitutionRelationshipGraph.svelte';

    interface Props {
        title?: string;
        description?: string | undefined;
        content?: string | undefined;
        isLoading?: boolean;
        error?: string | null;
        constitutionId?: string | null;
        onClose?: () => void;
    }

    let {
        title = 'Constitution Info',
        description = undefined,
        content = undefined,
        isLoading = false,
        error = null,
        constitutionId = null,
        onClose = () => {}
    }: Props = $props();

    let activeTab = $state<'content' | 'relationships'>('content');
    let parsedHtml = $derived(
        content ? DOMPurify.sanitize(String(marked.parse(content, { async: false }))) : ''
    );

    function closeModal() {
        onClose();
    }

    function handleKeydown(event: KeyboardEvent) {
        if (event.key === 'Escape') {
            closeModal();
        }
    }
</script>

<svelte:window onkeydown={handleKeydown} />

<div
    class="modal-overlay"
    onclick={(e) => {
        if (e.target === e.currentTarget) closeModal();
    }}
    transition:fade={{ duration: 150 }}
    role="button"
    aria-label="Close modal"
    tabindex="0"
    onkeydown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') closeModal();
    }}
>
    <div class="modal-content" transition:fade={{ duration: 150, delay: 50 }}>
        <button type="button" class="close-button" onclick={closeModal} aria-label="Close modal">
            <IconClose />
        </button>
        <h2>{title}</h2>
        {#if description}
            <p class="description"><em>{description}</em></p>
        {/if}

        {#if constitutionId}
            <div class="tabs">
                <button
                    type="button"
                    class="tab"
                    class:active={activeTab === 'content'}
                    onclick={() => (activeTab = 'content')}
                >
                    Content
                </button>
                <button
                    type="button"
                    class="tab"
                    class:active={activeTab === 'relationships'}
                    onclick={() => (activeTab = 'relationships')}
                >
                    Relationships
                </button>
            </div>
        {:else}
            <hr />
        {/if}

        {#if !constitutionId || activeTab === 'content'}
            {#if isLoading}
                <div class="loading-indicator">Loading content...</div>
            {:else if error}
                <div class="error-message">Error loading content: {error}</div>
            {:else if content}
                <div class="content-area">{@html parsedHtml}</div>
            {:else}
                <p>No content available.</p>
            {/if}
        {:else}
            <div class="relationships-container">
                <ConstitutionRelationshipGraph {constitutionId} width={640} height={380} />
            </div>
        {/if}
    </div>
</div>

<style lang="scss">
    @use '../styles/mixins' as *;

    .modal-overlay {
        position: fixed;
        top: 0;
        left: 0;
        width: 100%;
        height: 100%;
        background-color: rgba(0, 0, 0, 0.6);
        display: flex;
        justify-content: center;
        align-items: center;
        z-index: 1000;
    }

    .modal-content {
        @include base-card($shadow: var(--shadow-xl));
        padding: var(--space-lg);
        width: 90%;
        max-width: 720px;
        max-height: 82vh;
        overflow-y: auto;
        position: relative;
        @include custom-scrollbar($track-bg: var(--bg-surface), $thumb-bg: var(--primary-light), $width: 6px);
    }

    .close-button {
        @include icon-button($padding: var(--space-xs));
        position: absolute;
        top: var(--space-sm);
        right: var(--space-sm);
        font-size: 1.5em;
    }

    h2 {
        margin-top: 0;
        margin-bottom: var(--space-sm);
        color: var(--text-primary);
    }

    .description {
        font-size: 0.9em;
        color: var(--text-secondary);
        margin-bottom: var(--space-md);
    }

    hr {
        border: none;
        border-top: 1px solid var(--input-border);
        margin: var(--space-md) 0;
    }

    .tabs {
        display: flex;
        border-bottom: 1px solid var(--input-border);
        margin: var(--space-md) 0;
        gap: var(--space-sm);
    }

    .tab {
        padding: 8px 16px;
        background: none;
        border: none;
        border-bottom: 2px solid transparent;
        color: var(--text-secondary);
        cursor: pointer;

        &.active {
            color: var(--primary);
            border-bottom-color: var(--primary);
            font-weight: 600;
        }
    }

    .content-area {
        font-size: 0.9em;
        background-color: var(--bg-primary);
        padding: var(--space-md);
        border-radius: var(--radius-md);
        border: 1px solid var(--input-border);
        max-height: 52vh;
        overflow-y: auto;
        @include custom-scrollbar($track-bg: var(--bg-primary), $thumb-bg: var(--primary-light), $width: 6px);
    }

    .relationships-container {
        min-height: 380px;
    }

    .loading-indicator,
    .error-message {
        padding: var(--space-lg);
        text-align: center;
        color: var(--text-secondary);
        font-style: italic;
    }

    .error-message {
        color: var(--error);
    }
</style>

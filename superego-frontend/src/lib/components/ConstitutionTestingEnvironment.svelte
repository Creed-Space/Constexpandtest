<script lang="ts">
    import { testConstitution } from '$lib/api/rest.svelte';
    import MessageCard from './MessageCard.svelte';
    import IconRefresh from '~icons/fluent/arrow-clockwise-24-regular';
    import IconSend from '~icons/fluent/send-24-regular';

    let {
        constitutionText,
        onClose = () => {}
    }: {
        constitutionText: string;
        onClose?: () => void;
    } = $props();

    let isRunning = $state(false);
    let userInput = $state('');
    let error = $state<string | null>(null);
    let messages = $state<MessageType[]>([
        {
            type: 'system',
            content:
                'Sandbox testing environment. Prompts here run against your draft constitution and are not saved permanently.',
            nodeId: 'system-init'
        }
    ]);

    function resetTestEnvironment() {
        messages = [
            {
                type: 'system',
                content:
                    'Sandbox testing environment. Prompts here run against your draft constitution and are not saved permanently.',
                nodeId: 'system-init'
            }
        ];
        isRunning = false;
        error = null;
    }

    async function handleSubmit() {
        const prompt = userInput.trim();
        if (!prompt || isRunning) return;

        userInput = '';
        isRunning = true;
        error = null;
        messages = [
            ...messages,
            {
                type: 'human',
                content: prompt,
                nodeId: `user-${Date.now()}`
            }
        ];

        try {
            const result = await testConstitution(constitutionText, prompt);
            messages = [
                ...messages,
                {
                    type: 'ai',
                    content: result.response,
                    nodeId: 'superego'
                }
            ];
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        } finally {
            isRunning = false;
        }
    }
</script>

<div class="testing-environment">
    <div class="testing-header">
        <h2>Constitution Testing Environment</h2>
        <div class="header-controls">
            <button type="button" onclick={resetTestEnvironment}><IconRefresh /> Reset</button>
            <button type="button" onclick={onClose}>Close</button>
        </div>
    </div>

    {#if error}
        <div class="error-banner">{error}</div>
    {/if}

    <div class="messages-container">
        {#each messages as message, idx (message.nodeId + '-' + idx)}
            <MessageCard {message} />
        {/each}
    </div>

    <div class="input-container">
        <textarea
            bind:value={userInput}
            placeholder="Type a prompt to test your constitution..."
            disabled={isRunning}
            onkeydown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSubmit();
                }
            }}
        ></textarea>
        <button type="button" onclick={handleSubmit} disabled={!userInput.trim() || isRunning}>
            <IconSend /> {isRunning ? 'Testing...' : 'Test'}
        </button>
    </div>
</div>

<style lang="scss">
    .testing-environment {
        display: flex;
        flex-direction: column;
        gap: var(--space-md);
        padding: var(--space-md);
        background: var(--bg-surface);
        border-radius: var(--radius-md);
        max-height: 80vh;
    }

    .testing-header {
        display: flex;
        justify-content: space-between;
        align-items: center;

        h2 {
            margin: 0;
            font-size: 1.2rem;
        }
    }

    .header-controls {
        display: flex;
        gap: var(--space-xs);

        button {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            padding: 6px 12px;
            border: 1px solid var(--input-border);
            background: var(--bg-elevated);
            color: var(--text-primary);
            border-radius: var(--radius-sm);
            cursor: pointer;
        }
    }

    .messages-container {
        flex: 1;
        overflow-y: auto;
        min-height: 200px;
        max-height: 45vh;
    }

    .input-container {
        display: flex;
        gap: var(--space-sm);

        textarea {
            flex: 1;
            min-height: 60px;
            padding: 8px;
            border: 1px solid var(--input-border);
            border-radius: var(--radius-sm);
            background: var(--bg-elevated);
            color: var(--text-primary);
        }

        button {
            padding: 8px 16px;
            background: var(--primary);
            color: white;
            border: none;
            border-radius: var(--radius-sm);
            cursor: pointer;
        }
    }

    .error-banner {
        padding: 8px 12px;
        background: var(--error-bg);
        color: var(--error);
        border-radius: var(--radius-sm);
    }
</style>

<script lang="ts">
    import { onMount } from 'svelte';
    import { fetchConstitutionRelationships } from '$lib/api/rest.svelte';
    import { constitutionStore } from '$lib/state/constitutions.svelte';

    interface Props {
        constitutionId?: string | null;
        width?: number;
        height?: number;
    }

    let { constitutionId = undefined, width = 800, height = 500 }: Props = $props();

    interface GraphNode {
        id: string;
        title: string;
        type: 'original' | 'derived' | 'similar' | 'focus';
        description?: string;
        x: number;
        y: number;
    }

    interface GraphLink {
        source: string;
        target: string;
        type: 'derives' | 'similar' | 'references';
        strength: number;
    }

    let isLoading = $state(true);
    let error = $state<string | null>(null);
    let scale = $state(1);
    let nodes = $state<GraphNode[]>([]);
    let links = $state<GraphLink[]>([]);

    function computeRadialLayout(
        rawNodes: Array<Omit<GraphNode, 'x' | 'y'>>,
        w: number,
        h: number
    ): GraphNode[] {
        const cx = w / 2;
        const cy = h / 2;
        const radius = Math.max(110, Math.min(w, h) * 0.34);
        const peripheral = rawNodes.filter((n) => n.type !== 'focus');
        return rawNodes.map((n) => {
            if (n.type === 'focus') {
                return { ...n, x: cx, y: cy };
            }
            const idx = peripheral.findIndex((p) => p.id === n.id);
            const angle = (2 * Math.PI * Math.max(0, idx)) / Math.max(1, peripheral.length);
            return {
                ...n,
                x: cx + Math.cos(angle) * radius,
                y: cy + Math.sin(angle) * radius
            };
        });
    }

    async function loadGraph() {
        isLoading = true;
        error = null;
        try {
            let rawNodes: Array<Omit<GraphNode, 'x' | 'y'>> = [];
            let rawLinks: GraphLink[] = [];
            if (constitutionId) {
                try {
                    const data = await fetchConstitutionRelationships(constitutionId);
                    rawNodes = data.nodes ?? [];
                    rawLinks = data.links ?? [];
                } catch {
                    rawNodes = [];
                }
            }
            if (rawNodes.length === 0) {
                const focusTitle =
                    (constitutionId &&
                        constitutionStore.localConstitutions.find(
                            (c) => c.localStorageKey === constitutionId
                        )?.title) ||
                    'Selected Constitution';
                const focusId = constitutionId || 'focus';
                rawNodes = [
                    { id: focusId, title: focusTitle, type: 'focus' },
                    { id: 'orig-1', title: 'Universal Ethical Floor', type: 'original' },
                    { id: 'der-1', title: `${focusTitle} (Strict)`, type: 'derived' },
                    { id: 'sim-1', title: 'Human Rights Baseline', type: 'similar' },
                    { id: 'sim-2', title: 'Civic Integrity Guide', type: 'similar' }
                ];
                rawLinks = [
                    { source: 'orig-1', target: focusId, type: 'derives', strength: 0.8 },
                    { source: focusId, target: 'der-1', type: 'derives', strength: 0.75 },
                    { source: focusId, target: 'sim-1', type: 'similar', strength: 0.7 },
                    { source: focusId, target: 'sim-2', type: 'similar', strength: 0.65 }
                ];
            }
            nodes = computeRadialLayout(rawNodes, width, height);
            links = rawLinks;
        } catch (err) {
            error = err instanceof Error ? err.message : String(err);
        } finally {
            isLoading = false;
        }
    }

    function nodeById(id: string): GraphNode | undefined {
        return nodes.find((n) => n.id === id);
    }

    function getColorForNodeType(type: GraphNode['type']): string {
        switch (type) {
            case 'focus':
                return 'var(--primary)';
            case 'derived':
                return 'var(--success)';
            case 'original':
                return 'var(--secondary)';
            case 'similar':
                return 'var(--warning)';
        }
    }

    function truncateText(text: string, maxLength: number): string {
        return text.length > maxLength ? `${text.slice(0, maxLength)}...` : text;
    }

    onMount(() => {
        loadGraph();
    });
</script>

<div class="graph-container">
    {#if isLoading}
        <div class="loading-state"><p>Loading relationship graph...</p></div>
    {:else if error}
        <div class="error-state">
            <p>Error: {error}</p>
            <button type="button" class="retry-button" onclick={loadGraph}>Retry</button>
        </div>
    {:else}
        <div class="graph-header">
            <div class="legend">
                <span class="legend-item"><i style="background: var(--primary)"></i>Focus</span>
                <span class="legend-item"><i style="background: var(--success)"></i>Derived</span>
                <span class="legend-item"><i style="background: var(--secondary)"></i>Original</span>
                <span class="legend-item"><i style="background: var(--warning)"></i>Similar</span>
            </div>
            <div class="graph-controls">
                <button type="button" onclick={() => (scale = Math.min(2, scale + 0.2))}>Zoom In</button>
                <button type="button" onclick={() => (scale = Math.max(0.5, scale - 0.2))}>Zoom Out</button>
                <button type="button" onclick={() => (scale = 1)}>Reset</button>
            </div>
        </div>
        <div class="graph-view">
            <svg viewBox="0 0 {width} {height}" {width} {height}>
                <g transform="translate({width / 2}, {height / 2}) scale({scale}) translate({-width / 2}, {-height / 2})">
                    {#each links as link}
                        {@const src = nodeById(link.source)}
                        {@const dst = nodeById(link.target)}
                        {#if src && dst}
                            <line
                                x1={src.x}
                                y1={src.y}
                                x2={dst.x}
                                y2={dst.y}
                                stroke="var(--text-secondary)"
                                stroke-opacity="0.55"
                                stroke-width={Math.max(1.5, link.strength * 3)}
                                stroke-dasharray={link.type === 'similar' ? '5,4' : undefined}
                            />
                        {/if}
                    {/each}
                    {#each nodes as node (node.id)}
                        <g transform="translate({node.x}, {node.y})">
                            <circle
                                r={node.type === 'focus' ? 24 : 18}
                                fill={getColorForNodeType(node.type)}
                                stroke="white"
                                stroke-width="2"
                            >
                                <title>{node.title}{node.description ? ` - ${node.description}` : ''}</title>
                            </circle>
                            <text
                                dy="34"
                                text-anchor="middle"
                                fill="var(--text-primary)"
                                font-size="11"
                            >
                                {truncateText(node.title, 22)}
                            </text>
                        </g>
                    {/each}
                </g>
            </svg>
        </div>
    {/if}
</div>

<style lang="scss">
    .graph-container {
        width: 100%;
        height: 100%;
        display: flex;
        flex-direction: column;
    }

    .graph-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: var(--space-sm);
        border-bottom: 1px solid var(--input-border);
        flex-wrap: wrap;
        gap: var(--space-sm);
    }

    .legend {
        display: flex;
        gap: var(--space-md);
        font-size: 0.8rem;
    }

    .legend-item {
        display: inline-flex;
        align-items: center;
        gap: 6px;

        i {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            display: inline-block;
        }
    }

    .graph-controls {
        display: flex;
        gap: var(--space-xs);

        button {
            padding: 4px 8px;
            font-size: 0.8rem;
            background-color: var(--bg-elevated);
            color: var(--text-primary);
            border: 1px solid var(--input-border);
            border-radius: var(--radius-sm);
            cursor: pointer;
        }
    }

    .graph-view {
        flex: 1;
        overflow: hidden;

        svg {
            width: 100%;
            height: 100%;
        }
    }

    .loading-state,
    .error-state {
        padding: var(--space-lg);
        text-align: center;
        color: var(--text-secondary);
    }
</style>

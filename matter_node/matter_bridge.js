#!/usr/bin/env node
/**
 * Somfy Matter Bridge (Button Switches)
 * -------------------------------------
 * Bridges configured Somfy shades into Matter as discrete push-button switches
 * (UP, STOP / MY, DOWN for each shade).
 *
 * Configuration is loaded from ../config.json (or SOMFY_CONFIG_PATH), with
 * optional environment variable overrides:
 *   SOMFY_MYLINK_IP, SOMFY_MYLINK_PORT, SOMFY_SYSTEM_ID, SOMFY_DEVICE_ID,
 *   MATTER_NODE_ID, MATTER_PORT, MATTER_PASSCODE, MATTER_DISCRIMINATOR
 */

const fs = require('fs');
const path = require('path');
const net = require('net');
const { ServerNode, Endpoint } = require('@matter/main');
const { AggregatorEndpoint } = require('@matter/main/endpoints');
const { OnOffPlugInUnitDevice } = require('@matter/main/devices');
const { OnOffServer } = require('@matter/main/behaviors/on-off');
const { BridgedDeviceBasicInformationServer } = require('@matter/main/behaviors/bridged-device-basic-information');

function loadConfig() {
    const configPath = process.env.SOMFY_CONFIG_PATH || path.resolve(__dirname, '..', 'config.json');
    if (fs.existsSync(configPath)) {
        return JSON.parse(fs.readFileSync(configPath, 'utf8'));
    }
    return {};
}

function buildButtons(shades, deviceId) {
    const buttons = [];
    for (const shade of shades || []) {
        const targetId = shade.targetId || (deviceId ? `${deviceId}.${shade.channel}` : '');
        buttons.push(
            { id: `${shade.id}_up`,   label: `${shade.label} UP`,   method: 'mylink.move.up',   targetId },
            { id: `${shade.id}_stop`, label: `${shade.label} STOP`, method: 'mylink.move.stop', targetId },
            { id: `${shade.id}_down`, label: `${shade.label} DOWN`, method: 'mylink.move.down', targetId }
        );
    }
    return buttons;
}

const CONFIG = loadConfig();
const MYLINK_CFG = CONFIG.mylink || {};
const MATTER_CFG = CONFIG.matter || {};

const SOMFY_IP = process.env.SOMFY_MYLINK_IP || MYLINK_CFG.ip || '';
const SOMFY_PORT = Number(process.env.SOMFY_MYLINK_PORT || MYLINK_CFG.port || 44100);
const SYSTEM_ID = process.env.SOMFY_SYSTEM_ID || MYLINK_CFG.system_id || '';
const DEVICE_ID = process.env.SOMFY_DEVICE_ID || MYLINK_CFG.device_id || '';
const MATTER_NODE_ID = process.env.MATTER_NODE_ID || MATTER_CFG.node_id || 'somfy-matter-hub';
const MATTER_PORT = Number(process.env.MATTER_PORT || MATTER_CFG.port || 5540);
const MATTER_PASSCODE = Number(process.env.MATTER_PASSCODE || MATTER_CFG.passcode);
const MATTER_DISCRIMINATOR = Number(process.env.MATTER_DISCRIMINATOR || MATTER_CFG.discriminator);
const SHADES = MATTER_CFG.shades || [];
const BUTTONS = buildButtons(SHADES, DEVICE_ID);

function sendSomfy(method, targetId) {
    return new Promise((resolve) => {
        const payload = JSON.stringify({
            jsonrpc: '2.0',
            id: 1,
            method: method,
            params: {
                auth: SYSTEM_ID,
                targetID: targetId
            }
        }) + '\r\n';

        console.log(`[Somfy Socket] Sending ${method} to ${targetId}...`);
        const client = new net.Socket();
        client.setTimeout(4000);

        client.connect(SOMFY_PORT, SOMFY_IP, () => {
            client.write(payload);
        });

        client.on('data', (data) => {
            try {
                const res = JSON.parse(data.toString());
                console.log(`[Somfy Socket] Response:`, res);
                resolve(res);
            } catch {
                resolve(null);
            }
            client.destroy();
        });

        client.on('error', (err) => {
            console.error(`[Somfy Socket] Error:`, err.message);
            client.destroy();
            resolve(null);
        });

        client.on('timeout', () => {
            console.warn(`[Somfy Socket] Timeout.`);
            client.destroy();
            resolve(null);
        });
    });
}

async function main() {
    const missing = [];
    if (!SOMFY_IP) missing.push('SOMFY_MYLINK_IP / mylink.ip');
    if (!SYSTEM_ID) missing.push('SOMFY_SYSTEM_ID / mylink.system_id');
    if (!Number.isFinite(MATTER_PASSCODE) || MATTER_PASSCODE <= 0) missing.push('MATTER_PASSCODE / matter.passcode');
    if (!Number.isFinite(MATTER_DISCRIMINATOR)) missing.push('MATTER_DISCRIMINATOR / matter.discriminator');
    if (!BUTTONS.length) missing.push('matter.shades');
    if (BUTTONS.some((b) => !b.targetId)) missing.push('SOMFY_DEVICE_ID / mylink.device_id (or per-shade targetId)');
    if (missing.length) {
        throw new Error(
            `Missing Somfy Matter Bridge configuration: ${missing.join(', ')}. ` +
            'Copy config.example.json to config.json or set environment variables.'
        );
    }

    console.log('Starting Somfy Matter 3-Button Bridge...');

    const server = await ServerNode.create({
        id: MATTER_NODE_ID,
        network: { port: MATTER_PORT },
        commissioning: {
            passcode: MATTER_PASSCODE,
            discriminator: MATTER_DISCRIMINATOR
        },
        productDescription: {
            name: 'Somfy Matter Bridge',
            deviceType: 0x000E
        }
    });

    const aggregator = new Endpoint(AggregatorEndpoint, { id: 'aggregator' });
    await server.add(aggregator);

    for (const btn of BUTTONS) {
        class MomentaryButtonHandler extends OnOffServer {
            async on() {
                console.log(`[Button Pressed] ${btn.label}`);
                this.state.onOff = true;

                // Send the Somfy socket command asynchronously
                sendSomfy(btn.method, btn.targetId).catch(console.error);

                // Auto-reset state safely via endpoint.act outside transaction context
                setTimeout(async () => {
                    try {
                        await endpoint.act(agent => {
                            agent.onOff.state.onOff = false;
                        });
                    } catch (e) {
                        console.warn(`[Reset state error]: ${e.message}`);
                    }
                }, 800);
            }

            async off() {
                this.state.onOff = false;
            }
        }

        const deviceType = OnOffPlugInUnitDevice.with(MomentaryButtonHandler, BridgedDeviceBasicInformationServer);
        const endpoint = new Endpoint(deviceType, {
            id: btn.id,
            bridgedDeviceBasicInformation: {
                nodeLabel: btn.label,
                productName: btn.label,
                vendorName: 'Somfy',
                reachable: true
            },
            onOff: {
                onOff: false
            }
        });

        await aggregator.add(endpoint);
        console.log(`Registered button: ${btn.label}`);
    }

    await server.start();
    console.log('\n======================================================');
    console.log('✅ SOMFY 3-BUTTON MATTER BRIDGE IS RUNNING AND READY!');
    console.log('======================================================\n');
}

module.exports = { loadConfig, buildButtons };

if (require.main === module) {
    main().catch(console.error);
}

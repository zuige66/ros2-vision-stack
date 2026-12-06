package com.example.wheelcam.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.text.KeyboardOptions
import kotlinx.coroutines.launch

data class ProbeResult(val message: String, val ok: Boolean)

/**
 * 配置页（M3E）。
 *
 * 只做三件事：填地址、填令牌、测试连通性。所有网络探测都通过 [probe] 注入，
 * 页面本身不碰 HttpURLConnection，方便以后换实现。
 */
@Composable
fun SetupScreen(
    initialUrl: String,
    initialToken: String,
    editing: Boolean,
    validateUrl: (String) -> Boolean,
    probe: suspend (String, String) -> ProbeResult,
    onSave: (String, String) -> Unit,
    onAbout: () -> Unit,
) {
    var url by rememberSaveable { mutableStateOf(initialUrl) }
    var token by rememberSaveable { mutableStateOf(initialToken) }
    var testing by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<ProbeResult?>(null) }
    var urlError by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val cs = MaterialTheme.colorScheme

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 36.dp),
    ) {
        Text(
            if (editing) "连接设置" else "看护摄像头",
            style = MaterialTheme.typography.headlineLarge,
            color = cs.onBackground,
        )
        Spacer(Modifier.height(6.dp))
        Text(
            "填一次，之后打开就直接看画面。",
            style = MaterialTheme.typography.bodyMedium,
            color = cs.onSurfaceVariant,
        )

        Spacer(Modifier.height(28.dp))

        OutlinedTextField(
            value = url,
            onValueChange = {
                url = it
                urlError = false
            },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("服务器地址") },
            placeholder = { Text("http://1.2.3.4:18000") },
            singleLine = true,
            isError = urlError,
            supportingText = if (urlError) {
                { Text("地址格式不对，示例：1.2.3.4:18000") }
            } else {
                { Text("frp 映射后的公网地址，或局域网内的设备地址") }
            },
            keyboardOptions = KeyboardOptions(
                keyboardType = KeyboardType.Uri,
                imeAction = ImeAction.Next,
            ),
        )

        Spacer(Modifier.height(14.dp))

        OutlinedTextField(
            value = token,
            onValueChange = { token = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("访问令牌") },
            placeholder = { Text("可留空") },
            singleLine = true,
            supportingText = { Text("与服务端 viewer.yaml 的 token 一致；留空表示服务端未启用鉴权") },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        )

        Spacer(Modifier.height(24.dp))

        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            FilledTonalButton(
                onClick = {
                    val trimmed = url.trim()
                    if (!validateUrl(trimmed)) {
                        urlError = true
                        return@FilledTonalButton
                    }
                    testing = true
                    result = null
                    scope.launch {
                        result = probe(trimmed, token.trim())
                        testing = false
                    }
                },
                enabled = !testing,
                modifier = Modifier.weight(1f).height(52.dp),
            ) {
                if (testing) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(18.dp),
                        strokeWidth = 2.dp,
                        color = cs.onSecondaryContainer,
                    )
                    Spacer(Modifier.size(10.dp))
                    Text("测试中")
                } else {
                    Text("测试连接")
                }
            }

            Button(
                onClick = {
                    val trimmed = url.trim()
                    if (!validateUrl(trimmed)) {
                        urlError = true
                        return@Button
                    }
                    onSave(trimmed, token.trim())
                },
                enabled = !testing,
                modifier = Modifier.weight(1f).height(52.dp),
            ) {
                Text("保存并开始")
            }
        }

        result?.let {
            Spacer(Modifier.height(20.dp))
            Surface(
                shape = MaterialTheme.shapes.medium,
                color = if (it.ok) {
                    cs.secondaryContainer
                } else {
                    cs.errorContainer
                },
            ) {
                Text(
                    it.message,
                    modifier = Modifier.padding(16.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = if (it.ok) cs.onSecondaryContainer else cs.onErrorContainer,
                )
            }
        }

        Spacer(Modifier.height(28.dp))

        Text(
            "地址填 frp 映射后的公网地址。服务器出网带宽需 ≥ 2 Mbps，否则画面会卡顿并累积延迟。阶段 1 走明文 HTTP，仅用于打通验证。",
            style = MaterialTheme.typography.bodySmall,
            color = cs.onSurfaceVariant,
        )

        Spacer(Modifier.height(16.dp))

        TextButton(onClick = onAbout) {
            Text("关于")
        }
    }
}

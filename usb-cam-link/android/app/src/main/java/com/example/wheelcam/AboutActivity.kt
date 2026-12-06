package com.example.wheelcam

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.example.wheelcam.ui.AboutScreen
import com.example.wheelcam.ui.theme.WheelCamTheme

/** 关于页。内容与结构参考 d/workplace/todo 的 AboutScreen，按看护端的实际情况改写。 */
class AboutActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            WheelCamTheme {
                AboutScreen(onBack = { finish() })
            }
        }
    }
}

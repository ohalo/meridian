import axios from 'axios';

// 创建axios实例。
// 单人本地系统免登录（后端 AUTH_ENABLED 默认关，端点自动管理员放行）：
// 不注入 Authorization、无 401 跳转拦截。安全边界是 127.0.0.1 绑定。
const instance = axios.create();

export default instance;

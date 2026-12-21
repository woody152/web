import requests

from palmmicrostock import PalmmicroTask
from palmmicroapi import PalmmicroDataFrame

"""
_tgprivate.py 示意如下, 把自己的TOKEN补全即可:
TG_TOKEN = '1588455042:'
WECHAT_KEY = 'de623495-'
arSymbolKey = {'SH501018': '4ae049cf-',
               'SH513350': 'f89e61c3-',
               'SZ159502': '77587772-',
               'SZ159518': '6825c008-',
               'SZ159985': 'e3493a9f-',
               'SZ160719': 'c141ef0e-',
               'SZ160723': '214a82ed-',
               'SZ161116': '3aa02e95-',
               'SZ161125': '7a07e997-',
               'SZ161127': 'b1baa93d-',
               'SZ161129': '2c4b770c-',
               'SZ161130': '8cc5e2fb-',
               'SZ161226': '83fc44d8-',
               'SZ162411': '0293a648-',
               'SZ162415': '4b2ebe8a-',
               'SZ163208': 'fd3d8476-',
               'SZ164701': 'd610a286-',
               'SZ164824': '132ada6c-',
               'SZ164906': '72f83747-',
               'SZ165513': '78b9c5cf-'
              }
"""

class TelegramMsg:
	FENCE = ' | '

	def __init__(self, bRunning):
		if not bRunning:
			self.bRunning = False
			return
		try:
			from _tgprivate import WECHAT_KEY	# type: ignore
			from _tgprivate import arSymbolKey	# type: ignore
			self.arSendMsg = {}
			self.arSendMsg['telegram'] = self._getSendMsgArray('telegram', WECHAT_KEY)
			for strSymbol, strKey in arSymbolKey.items():
				self.arSendMsg[strSymbol] = self._getSendMsgArray(strSymbol, strKey)
			self.bRunning = True
		except (ImportError):
			# _tgprivate模块不存在
			self.bRunning = False

	def IsRunning(self):
		return self.bRunning
	
	def _getSendMsgArray(self, group, strKey):
		ar = {'key': strKey,
        	  'last': '',
          	  'msg': {}
    		 }
		task = PalmmicroTask(group + 'Msg', self._sendGroupMsg, 4, (group, ))
		task.start(2)
		return ar

	def _sendGroupMsg(self, group):
		ar = self.arSendMsg[group]
		arMsg = ar['msg']
		if len(arMsg) == 0:
			return
		strTime = PalmmicroDataFrame.GetBeijingTime() + self.FENCE
		iTotal = len(strTime.encode('utf-8'))
		strAll = ''
		arAll = []
		for strMsg in arMsg.values():
			iLen = len(strMsg.encode('utf-8'))
			if iTotal + iLen > 2046:
				print('too many message in group: ', group)
				break
			elif strMsg not in arAll:
				arAll.append(strMsg)
				strAll += strMsg + '\n\n'
				iTotal += iLen + 2
		arMsg.clear()
		strMsg = strAll[:-2]
		if strMsg != ar['last']:
			ar['last'] = strMsg
			self.SendWechatMsg(strTime + strMsg, ar['key'])
			"""
			if group == 'telegram':
			self.api.SendMsg(strMsg[:20], TG_TOKEN)
			"""

	@staticmethod
	def SendWechatMsg(strMsg, strKey, strType = 'text'):
		url = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=' + strKey
		arWechatMsg = {'msgtype': strType,  
					   strType: {'content': strMsg}
					  }
		try:
			response = requests.post(url, json=arWechatMsg, headers={'Content-Type': 'application/json'})
			response.raise_for_status()  # Raise an exception for HTTP errors
			if response.status_code == 200:
				...
				#response_data = response.json()  # Parse the JSON response data
				#print('Response data:', response_data)
			else:
				print('Failed to send POST request. Status code:', response.status_code)
		except requests.exceptions.RequestException as e:
			print('SendWechatMsg Error occurred:', e)

	def UpdateData(self, pdf, stock, mkt_stock, strType, strMktType):
		strMktSymbol = mkt_stock.GetSymbol()
		strSymbol = stock.GetSymbol()
		strMsgType = strSymbol + strMktSymbol + strType
		ar = pdf.GetData(strSymbol, strMktSymbol, strType)
		fRatio = ar['Percent']
		strDebug = str(round(fRatio * 100.0, 2)) + '%'
		iSize = ar['SymbolSize']
		strDebug += self.FENCE + stock.GetTypeDisplay(strMktType) + ' ' + pdf.CombineSizeAndPrice(strSymbol, stock, iSize, strType)
		iMktSize = ar['HedgeSize']
		strDebug += self.FENCE + mkt_stock.GetTypeDisplay(strType) + ' ' + pdf.CombineSizeAndPrice(strMktSymbol, mkt_stock, iMktSize, strMktType)
		if ar['Note'] != '':
			strDebug += self.FENCE + ar['Note']
		#if (fRatio < -0.001 and strType == 'SELL') or (fRatio > 0.001 and strType == 'BUY'):
			#print(f'{strDebug}{self.FENCE}对冲值:{iSize / iMktSize:.0f}')
		if iMktSize >= 100 and ((fRatio < -0.01 and strType == 'SELL') or (fRatio > 0.005 and strType == 'BUY')):
			self._postMsg(strDebug, strMsgType)
		if strSymbol in self.arSendMsg:
			self._postMsg(strDebug, strMsgType, strSymbol)		

	def _postMsg(self, strMsg, strType, group = 'telegram'):
		arMsg = self.arSendMsg[group].get('msg', {})
		if group == 'telegram':
			arMsg[strType] = strMsg
		elif group in self.arSendMsg:
			arMsg[strType] = strMsg.replace(' ' + group, '')
